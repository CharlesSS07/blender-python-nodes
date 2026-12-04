"""A kernel that runs cells inside Blender's own Python, on the main thread.

It is what lets a cell build geometry, set up scenes and render. It mimics the
parts of IPython people rely on in notebooks:

  !cmd                run a shell command, stream its output
  x = !cmd            capture output lines into a list (with .s / .n / .p like IPython's SList)
  !echo {expr} $var   python expressions and variables are expanded into the command
  %pip install pkg    install into Blender's Python
  last expression     displayed as the cell result
  display(obj)        rich display (images, html, markdown, bpy images)
"""

import ast
import base64
import builtins
import io
import linecache
import os
import pickle
import re
import shlex
import subprocess
import sys
import tempfile
import time
import traceback
import uuid

from . import environment


class SList(list):
    """List of output lines, like IPython's SList."""

    @property
    def s(self):
        return " ".join(self)

    @property
    def n(self):
        return "\n".join(self)

    @property
    def p(self):
        return [os.path.abspath(x) for x in self]

    def grep(self, pattern):
        r = re.compile(pattern)
        return SList([x for x in self if r.search(x)])


_ASSIGN_SHELL = re.compile(r"^(\s*)([A-Za-z_][\w\.\[\]\'\", ]*?)\s*=\s*!(.*)$")
_SHELL = re.compile(r"^(\s*)!(.*)$")
_MAGIC = re.compile(r"^(\s*)%(\w+)\s*(.*)$")


def transform_source(src):
    """Rewrite IPython-style shell lines into calls to __pn_sh."""
    out = []
    in_triple = None
    for line in src.split("\n"):
        stripped = line
        if in_triple is None:
            m = _ASSIGN_SHELL.match(line)
            if m and not m.group(2).strip().endswith(("=", "!", "<", ">")):
                line = f"{m.group(1)}{m.group(2)} = __pn_sh({m.group(3)!r}, capture=True)"
            else:
                m = _SHELL.match(line)
                if m:
                    line = f"{m.group(1)}__pn_sh({m.group(2)!r})"
                else:
                    m = _MAGIC.match(line)
                    if m and m.group(2) in ("pip", "sh", "cd", "env", "time"):
                        line = f"{m.group(1)}__pn_magic({m.group(2)!r}, {m.group(3)!r})"
        # very small triple-quote tracker so shell rewriting is skipped inside docstrings
        for q in ('"""', "'''"):
            n = stripped.count(q)
            if n % 2 == 1:
                if in_triple is None:
                    in_triple = q
                elif in_triple == q:
                    in_triple = None
        out.append(line)
    return "\n".join(out)


class BlenderKernel:
    """Executes synchronously; events go straight to emit()."""

    kind = "BLENDER"
    language = "python"

    def __init__(self, emit, cwd=""):
        self.emit = emit
        self.session_id = uuid.uuid4().hex
        self.count = 0
        self.ready = True
        self.alive = True
        self.cwd = os.path.expanduser(cwd) if cwd else ""
        self.ns = {}
        self._token = None
        self._reset_namespace()

    # ------------------------------------------------------------------ namespace
    def _reset_namespace(self):
        import math

        import bpy
        import mathutils
        import numpy as np

        self.ns.clear()
        self.ns.update({
            "__name__": "__main__",
            "__builtins__": builtins,
            "bpy": bpy,
            "C": bpy.context,
            "D": bpy.data,
            "np": np,
            "math": math,
            "mathutils": mathutils,
            "Vector": mathutils.Vector,
            "display": self.display,
            "render": self.render,
            "sh": self._sh,
            "__pn_sh": self._sh,
            "__pn_magic": self._magic,
            "__pn_out": {},
            "__pn_export": self.export_value,
            "__pn_import": self.import_value,
            "Out": {},
            "HTML": HTML,
            "Markdown": Markdown,
            "Image": ImageFile,
            "Video": Video,
        })

    def start(self):
        self.emit(("ready", {"language_info": {"name": "python"}, "implementation": "blender"}))

    def shutdown(self):
        self.alive = False
        self.ns.clear()

    def interrupt(self):
        pass  # runs on the main thread; nothing to interrupt from outside

    # ------------------------------------------------------------------ io helpers
    def _flush(self):
        for w in (sys.stdout, sys.stderr):
            if isinstance(w, _Writer):
                w.flush()

    def _stream(self, name, text):
        if text and self._token is not None:
            self.emit(("iopub", self._token, "stream", {"name": name, "text": text}, {}))

    def display(self, *objs, **kw):
        self._flush()
        for obj in objs:
            bundle = format_object(obj)
            if bundle:
                self.emit(("iopub", self._token, "display_data", {"data": bundle, "metadata": {}}, {}))

    def _sh(self, cmd, capture=False):
        cmd = self._expand(cmd)
        self._flush()
        env = environment.login_env()
        proc = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                cwd=self.cwd or None, env=env, stdin=subprocess.DEVNULL)
        lines = []
        for raw in iter(proc.stdout.readline, b""):
            text = raw.decode("utf8", "replace")
            if capture:
                lines.append(text.rstrip("\n"))
            else:
                self._stream("stdout", text)
        proc.wait()
        if capture:
            return SList(lines)
        if proc.returncode:
            self._stream("stderr", f"[exit status {proc.returncode}]\n")
        return None

    def _expand(self, cmd):
        ns = self.ns

        def brace(m):
            try:
                return str(eval(m.group(1), ns))
            except Exception:
                return m.group(0)

        def dollar(m):
            name = m.group(1)
            if name in ns:
                return str(ns[name])
            return m.group(0)

        cmd = re.sub(r"(?<!\{)\{([^{}]+)\}(?!\})", brace, cmd)
        cmd = re.sub(r"(?<![\$\\])\$([A-Za-z_]\w*)", dollar, cmd)
        return cmd

    def _magic(self, name, arg):
        if name == "pip":
            return self._sh(f"{shlex.quote(sys.executable)} -m pip {arg}")
        if name == "sh":
            return self._sh(arg)
        if name == "cd":
            path = os.path.expanduser(self._expand(arg).strip() or "~")
            path = os.path.join(self.cwd or os.getcwd(), path)
            self.cwd = os.path.normpath(path)
            return self.cwd
        if name == "env":
            if "=" in arg:
                k, v = arg.split("=", 1)
                os.environ[k.strip()] = v.strip()
            return {k: v for k, v in os.environ.items()} if not arg else None
        if name == "time":
            t0 = time.perf_counter()
            r = eval(arg, self.ns)
            self._stream("stdout", f"Wall time: {time.perf_counter() - t0:.3f}s\n")
            return r

    def render(self, scene=None, samples=None, resolution=None, engine=None, percentage=None, array=False):
        """Render a scene and return the result as a packed Image (displayed when returned).

        array=True returns the render as a float32 numpy array (H, W, 4) in scene-linear values, top row first,
        without creating an Image: the form for parameter sweeps and measurements."""
        import bpy

        scene = scene or bpy.context.scene
        r = scene.render
        saved = (r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage)
        saved_samples = None
        try:
            if engine:
                r.engine = engine
            if resolution:
                r.resolution_x, r.resolution_y = resolution
            if percentage:
                r.resolution_percentage = percentage
            if samples is not None:
                if r.engine == "CYCLES":
                    saved_samples = scene.cycles.samples
                    scene.cycles.samples = samples
                elif hasattr(scene, "eevee"):
                    saved_samples = scene.eevee.taa_render_samples
                    scene.eevee.taa_render_samples = samples
            bpy.ops.render.render(write_still=False, scene=scene.name)
            if array:
                return self._render_array(scene)
            tmp = os.path.join(tempfile.mkdtemp(prefix="pynodes-render-"), "render.png")
            bpy.data.images["Render Result"].save_render(tmp, scene=scene)
            img = bpy.data.images.load(tmp)
            img.pack()
            img.name = f"render_{scene.name}"
            try:
                os.remove(tmp)
            except OSError:
                pass
            return img
        finally:
            r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage = saved
            if saved_samples is not None:
                if r.engine == "CYCLES":
                    scene.cycles.samples = saved_samples
                else:
                    scene.eevee.taa_render_samples = saved_samples

    @staticmethod
    def _render_array(scene):
        import bpy
        import numpy as np

        fmt = scene.render.image_settings
        saved = (fmt.file_format, fmt.color_depth, fmt.color_mode)
        tmp = os.path.join(tempfile.mkdtemp(prefix="pynodes-render-"), "render.exr")
        try:
            fmt.file_format, fmt.color_depth, fmt.color_mode = "OPEN_EXR", "32", "RGBA"
            bpy.data.images["Render Result"].save_render(tmp, scene=scene)
        finally:
            fmt.file_format, fmt.color_depth, fmt.color_mode = saved
        img = bpy.data.images.load(tmp)
        try:
            w, h = img.size[:]
            px = np.empty(w * h * 4, np.float32)
            img.pixels.foreach_get(px)
            return px.reshape(h, w, 4)[::-1].copy()
        finally:
            bpy.data.images.remove(img)
            try:
                os.remove(tmp)
            except OSError:
                pass

    # ------------------------------------------------------------------ value passing
    def export_value(self, key):
        return base64.b64encode(pickle.dumps(portable(self.ns["__pn_out"].get(key)))).decode()

    def import_value(self, data):
        return pickle.loads(base64.b64decode(data))

    # ------------------------------------------------------------------ execute
    def execute(self, token, code, silent=False, user_expressions=None, store_history=None):
        """Run code now (main thread). Emits iopub events and a final ('done', token, reply)."""
        self._token = None if silent else token
        reply = {"status": "ok", "execution_count": self.count, "user_expressions": {}}
        if not silent:
            self.count += 1
            reply["execution_count"] = self.count
        fname = f"<cell {self.count}>" if not silent else "<pynodes>"
        out, err = sys.stdout, sys.stderr
        sys.stdout = _Writer(self, "stdout")
        sys.stderr = _Writer(self, "stderr")
        old_cwd = None
        try:
            if self.cwd and os.path.isdir(self.cwd):
                old_cwd = os.getcwd()
                os.chdir(self.cwd)
            src = transform_source(code)
            linecache.cache[fname] = (len(src), None, src.splitlines(True), fname)
            tree = ast.parse(src, filename=fname)
            last = None
            if tree.body and isinstance(tree.body[-1], ast.Expr) and not code.rstrip().endswith(";"):
                last = ast.Expression(tree.body.pop().value)
            exec(compile(tree, fname, "exec"), self.ns)
            if last is not None:
                value = eval(compile(last, fname, "eval"), self.ns)
                if value is not None and not silent:
                    self.ns["Out"][self.count] = value
                    self.ns["_"] = value
                    bundle = format_object(value)
                    self._flush()
                    if bundle:
                        self.emit(("iopub", token, "execute_result",
                                   {"data": bundle, "metadata": {}, "execution_count": self.count}, {}))
            for k, expr in (user_expressions or {}).items():
                try:
                    v = eval(expr, self.ns)
                    reply["user_expressions"][k] = {"status": "ok", "data": {"text/plain": repr(v)}}
                except Exception as e:
                    reply["user_expressions"][k] = {"status": "error", "ename": type(e).__name__,
                                                    "evalue": str(e)}
        except KeyboardInterrupt:
            reply = self._error(token, *sys.exc_info(), reply=reply)
        except Exception:
            reply = self._error(token, *sys.exc_info(), reply=reply)
        finally:
            for w in (sys.stdout, sys.stderr):
                if isinstance(w, _Writer):
                    w.flush()
            sys.stdout, sys.stderr = out, err
            if old_cwd:
                try:
                    os.chdir(old_cwd)
                except OSError:
                    pass
            self._token = None
        self.emit(("done", token, reply))

    def _error(self, token, etype, evalue, tb, reply):
        frames = traceback.extract_tb(tb)
        # keep only frames from cell code onwards (drop this module's machinery)
        keep = [i for i, f in enumerate(frames) if f.filename.startswith("<cell")]
        if keep:
            frames = frames[keep[0]:]
        lines = [f"\x1b[31m{'-' * 75}\x1b[0m", f"\x1b[31m{etype.__name__}\x1b[0m    Traceback (most recent call last)"]
        for f in frames:
            lines.append(f"\x1b[32m{f.filename}\x1b[0m, line \x1b[32m{f.lineno}\x1b[0m, in \x1b[36m{f.name}\x1b[0m")
            if f.line:
                lines.append(f"    {f.line}")
        lines.append(f"\x1b[31m{etype.__name__}\x1b[0m: {evalue}")
        content = {"ename": etype.__name__, "evalue": str(evalue), "traceback": lines}
        self._flush()
        if token is not None:
            self.emit(("iopub", token, "error", content, {}))
        reply = dict(reply)
        reply.update({"status": "error", "ename": etype.__name__, "evalue": str(evalue)})
        return reply


class HTML:
    def __init__(self, data):
        self.data = data

    def _repr_html_(self):
        return self.data


class Markdown:
    def __init__(self, data):
        self.data = data

    def _repr_markdown_(self):
        return self.data


class ImageFile:
    """Display an image file or PNG/JPEG bytes (like IPython.display.Image)."""

    def __init__(self, data=None, filename=None):
        if filename is None and isinstance(data, str):
            filename, data = data, None
        if filename is not None:
            with open(os.path.expanduser(filename), "rb") as f:
                data = f.read()
        self.data = data

    def _repr_mimebundle_(self):
        mime = "image/jpeg" if self.data[:3] == b"\xff\xd8\xff" else "image/png"
        return {mime: base64.b64encode(self.data).decode()}


class Video:
    """Display a video file (played with ffmpeg on the canvas)."""

    def __init__(self, filename):
        self.filename = os.path.abspath(os.path.expanduser(filename))

    def _repr_mimebundle_(self):
        return {"x-pynodes/video": self.filename, "text/plain": f"<Video {self.filename}>"}


class _Writer(io.TextIOBase):
    def __init__(self, kernel, name):
        self.kernel = kernel
        self.name = name
        self.buf = []

    def writable(self):
        return True

    def write(self, s):
        if s:
            self.buf.append(s)
            if "\n" in s and sum(len(b) for b in self.buf) > 4096:
                self.flush()
        return len(s)

    def flush(self):
        if self.buf:
            text = "".join(self.buf)
            self.buf = []
            self.kernel._stream(self.name, text)


def format_object(obj):
    """Build a MIME bundle for obj, similar to IPython's display formatter."""
    try:
        import bpy

        if isinstance(obj, bpy.types.Image):
            return {"x-blender/image": obj.name, "text/plain": repr(obj)}
    except Exception:
        pass
    bundle = {}
    if hasattr(obj, "_repr_mimebundle_"):
        try:
            r = obj._repr_mimebundle_()
            if isinstance(r, tuple):
                r = r[0]
            if r:
                bundle.update(r)
        except Exception:
            pass
    for meth, mime in (("_repr_png_", "image/png"), ("_repr_jpeg_", "image/jpeg"), ("_repr_svg_", "image/svg+xml"),
                       ("_repr_html_", "text/html"), ("_repr_markdown_", "text/markdown"),
                       ("_repr_latex_", "text/latex"), ("_repr_json_", "application/json")):
        if mime in bundle or not hasattr(obj, meth):
            continue
        try:
            v = getattr(obj, meth)()
        except Exception:
            continue
        if v is None:
            continue
        if isinstance(v, tuple):
            v = v[0]
        if mime in ("image/png", "image/jpeg") and isinstance(v, bytes):
            v = base64.b64encode(v).decode()
        bundle[mime] = v
    if "text/plain" not in bundle:
        try:
            import pprint

            bundle["text/plain"] = pprint.pformat(obj, width=100) if isinstance(obj, (dict, list, tuple, set)) \
                else repr(obj)
        except Exception as e:
            bundle["text/plain"] = f"<unrepresentable {type(obj).__name__}: {e}>"
    return bundle


def _mesh_dict(mesh, name, matrix=None):
    import numpy as np

    n = len(mesh.vertices)
    verts = np.empty(n * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", verts)
    loops = np.empty(len(mesh.loops), dtype=np.int32)
    mesh.loops.foreach_get("vertex_index", loops)
    sizes = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get("loop_total", sizes)
    if len(sizes) and (sizes == sizes[0]).all():
        faces = loops.reshape(-1, int(sizes[0]))
    else:
        faces = np.split(loops, np.cumsum(sizes)[:-1]) if len(sizes) else []
    out = {"name": name, "verts": verts.reshape(-1, 3), "faces": faces}
    if matrix is not None:
        out["matrix_world"] = np.array(matrix, dtype=np.float32)
    return out


def portable(value, depth=0):
    """Blender data cannot leave the Blender process. Convert it to plain Python / numpy:
    Image -> float32 array (H, W, 4); mesh Object or Mesh -> dict(verts, faces, matrix_world);
    other Objects -> dict(name, type, matrix_world); mathutils types -> arrays. Containers recurse."""
    import bpy
    import mathutils
    import numpy as np

    if depth > 4:
        return value
    if isinstance(value, bpy.types.Image):
        w, h = value.size
        px = np.empty(w * h * value.channels, dtype=np.float32)
        value.pixels.foreach_get(px)
        return px.reshape(h, w, value.channels)[::-1]
    if isinstance(value, bpy.types.Mesh):
        return _mesh_dict(value, value.name)
    if isinstance(value, bpy.types.Object):
        if value.type == "MESH":
            dg = bpy.context.evaluated_depsgraph_get()
            ev = value.evaluated_get(dg)
            m = ev.to_mesh()
            try:
                return _mesh_dict(m, value.name, value.matrix_world)
            finally:
                ev.to_mesh_clear()
        return {"name": value.name, "type": value.type, "matrix_world": np.array(value.matrix_world)}
    if isinstance(value, (mathutils.Vector, mathutils.Matrix, mathutils.Quaternion, mathutils.Euler,
                          mathutils.Color)):
        return np.array(value)
    if isinstance(value, bpy.types.bpy_prop_collection):
        return [portable(v, depth + 1) for v in value]
    if isinstance(value, (list, tuple)):
        return type(value)(portable(v, depth + 1) for v in value)
    if isinstance(value, dict):
        return {k: portable(v, depth + 1) for k, v in value.items()}
    if isinstance(value, bpy.types.ID):
        return {"name": value.name, "type": type(value).__name__}
    return value
