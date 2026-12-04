"""Kernel runtimes, the job scheduler and the main-thread event pump.

Nothing here is saved in the .blend file. Cells persist their code and outputs;
kernels are started on demand when a cell runs.

Jobs are generators that yield Exec requests. The pump submits a request when
its kernel is free and sends the reply back into the generator, so one job can
move values between kernels (python -> blender -> remote) step by step.
"""

import ast
import os
import queue
import time
import traceback
import uuid

import bpy

from . import environment, jupyter
from .blender_kernel import BlenderKernel

EVENTS = queue.Queue()  # (source_id, event_tuple) from worker threads and renderers
RUNTIMES = {}  # (tree_name, kernel_name) -> KernelRuntime
BY_ID = {}  # runtime id -> KernelRuntime
JOBS = []
TOKENS = {}  # token -> (job, Exec)
STARTED = {}  # cell uid -> time.time() when it started running
PENDING_CLEAR = set()

PYTHON_BOOTSTRAP = r"""
def __pn_setup():
    import base64, pickle, builtins
    g = globals()
    g.setdefault('__pn_out', {})
    g['__pn_export'] = lambda k: base64.b64encode(pickle.dumps(g['__pn_out'].get(k))).decode()
    g['__pn_import'] = lambda s: pickle.loads(base64.b64decode(s))
    try:
        import matplotlib
        if 'inline' not in matplotlib.get_backend():
            get_ipython().run_line_magic('matplotlib', 'inline')
    except Exception:
        pass
__pn_setup(); del __pn_setup
"""


class Exec:
    __slots__ = ("kernel", "code", "silent", "user_expressions", "cell", "tree")

    def __init__(self, kernel, code, silent=False, user_expressions=None, cell=None, tree=None):
        self.kernel = kernel
        self.code = code
        self.silent = silent
        self.user_expressions = user_expressions or {}
        self.cell = cell
        self.tree = tree


class KernelFailed(Exception):
    pass


class KernelRuntime:
    def __init__(self, tree_name, kdef):
        self.id = uuid.uuid4().hex
        self.tree_name = tree_name
        self.name = kdef.name
        self.kind = kdef.kind
        self.state = "starting"
        self.error = ""
        self.inflight = None
        self.deferred = None
        self.language = "python"
        self.impl = None
        self.started_at = time.time()
        self.boot_pending = False
        BY_ID[self.id] = self
        self._start(kdef)

    @property
    def session_id(self):
        return self.impl.session_id if self.impl else ""

    def _emit(self, ev):
        EVENTS.put((self.id, ev))

    def _start(self, kdef):
        tree = bpy.data.node_groups.get(self.tree_name)
        cwd = bpy.path.abspath(kdef.cwd) if kdef.cwd else (os.path.dirname(bpy.data.filepath) if bpy.data.filepath
                                                            else os.path.expanduser("~"))
        try:
            if kdef.kind == "BLENDER":
                self.impl = BlenderKernel(self._emit, cwd=cwd)
                self.impl.start()
                return
            spec = {"kind": kdef.kind, "cwd": cwd}
            if kdef.kind == "PYTHON":
                from .. import prefs

                py = bpy.path.abspath(kdef.python) if kdef.python else environment.default_python(
                    prefs.get().python)
                if not py:
                    raise KernelFailed(
                        "No Python interpreter with ipykernel was found.\n"
                        "Fix: Canvas sidebar > Kernels > 'Create Kernel Environment', or set an interpreter "
                        "that has ipykernel (pip install ipykernel).")
                spec["python"] = py
            elif kdef.kind == "KERNELSPEC":
                specs = jupyter.find_kernelspecs()
                if kdef.spec not in specs:
                    raise KernelFailed(f"Kernelspec '{kdef.spec}' not found. Installed: {', '.join(specs) or 'none'}")
                s = specs[kdef.spec]
                spec.update(argv=s["argv"], env=s["env"], interrupt_mode=s["interrupt_mode"])
            elif kdef.kind == "SSH":
                if not kdef.host:
                    raise KernelFailed("SSH kernel needs a host")
                spec.update(host=kdef.host, remote_python=kdef.remote_python or "python3",
                            remote_cwd=kdef.remote_cwd, ssh=environment.which("ssh") or "ssh",
                            startup_timeout=120)
            elif kdef.kind == "CONNECTION":
                spec["connection_file"] = bpy.path.abspath(kdef.connection_file)
            self.impl = jupyter.JupyterKernel(spec, self._emit, env=environment.login_env())
            self.impl.start()
        except KernelFailed as e:
            self._fail(str(e))
        except Exception as e:
            self._fail(f"{type(e).__name__}: {e}")

    def _fail(self, msg):
        self.state = "dead"
        self.error = msg
        self._emit(("died", msg))

    def busy(self):
        return self.inflight is not None or self.deferred is not None

    def submit(self, token, req):
        if self.kind == "BLENDER":
            # run on the next pump tick so the UI can show the running state first
            self.deferred = (token, req)
        else:
            self.inflight = token
            self.impl.execute(token, req.code, silent=req.silent, user_expressions=req.user_expressions)
        self.state = "busy"

    def run_deferred(self):
        token, req = self.deferred
        self.deferred = None
        self.inflight = token
        self.impl.execute(token, req.code, silent=req.silent, user_expressions=req.user_expressions)

    def interrupt(self):
        if self.impl:
            self.impl.interrupt()

    def shutdown(self):
        if self.impl:
            try:
                self.impl.shutdown()
            except Exception:
                pass
        self.state = "dead"
        BY_ID.pop(self.id, None)


# ---------------------------------------------------------------------------- lookups

def find_tree(name):
    t = bpy.data.node_groups.get(name)
    return t if t is not None and t.bl_idname == "PNCanvasTree" else None


def find_cell(tree, uid):
    if tree is None:
        return None
    for n in tree.nodes:
        if n.bl_idname == "PNCellNode" and n.uid == uid:
            return n
    return None


def get_runtime(tree, kernel_name, start=True):
    key = (tree.name, kernel_name)
    rt = RUNTIMES.get(key)
    if rt is not None and rt.state == "dead" and start:
        rt = None
    if rt is None and start:
        kdef = tree.kernels.get(kernel_name)
        if kdef is None:
            raise KernelFailed(f"No kernel named '{kernel_name}' on this canvas")
        rt = KernelRuntime(tree.name, kdef)
        RUNTIMES[key] = rt
        if rt.state != "dead" and rt.kind != "BLENDER":
            rt.boot_pending = True
        ensure_pump()
    return rt


def runtime_if_running(tree, kernel_name):
    rt = RUNTIMES.get((tree.name, kernel_name))
    return rt if rt is not None and rt.state != "dead" else None


def session_of(tree, kernel_name):
    rt = runtime_if_running(tree, kernel_name)
    return rt.session_id if rt else ""


def shutdown_kernel(tree, kernel_name):
    rt = RUNTIMES.pop((tree.name, kernel_name), None)
    if rt:
        cancel_jobs_for(rt, "kernel stopped")
        rt.shutdown()


def restart_kernel(tree, kernel_name):
    shutdown_kernel(tree, kernel_name)
    get_runtime(tree, kernel_name)


def interrupt_kernel(tree, kernel_name):
    rt = runtime_if_running(tree, kernel_name)
    if rt:
        rt.interrupt()
        cancel_jobs_for(rt, "interrupted", keep_running=True)


def shutdown_all():
    for rt in list(RUNTIMES.values()):
        try:
            rt.shutdown()
        except Exception:
            pass
    RUNTIMES.clear()
    BY_ID.clear()
    JOBS.clear()
    TOKENS.clear()


# ---------------------------------------------------------------------------- planning

def assigned_names(code):
    """Names a cell binds at top level (assignments, for targets, defs, imports, with-as)."""
    from .blender_kernel import transform_source

    try:
        tree = ast.parse(transform_source(code))
    except SyntaxError:
        return set()
    names = set()
    scopes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda, ast.ListComp, ast.SetComp,
              ast.DictComp, ast.GeneratorExp)
    stack = [tree]
    while stack:
        for n in ast.iter_child_nodes(stack.pop()):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                names.add(n.id)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                names.update((a.asname or a.name.split(".")[0]) for a in n.names)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(n.name)  # the name is bound here; its body is another scope
            elif not isinstance(n, scopes):
                stack.append(n)
    return names


def cell_inputs(node):
    """[(var_name, source_node)] for linked PNSocket inputs."""
    out = []
    for s in node.inputs:
        if s.bl_idname == "PNSocket" and s.is_linked and s.links:
            link = s.links[0]
            if link.is_valid and not link.is_muted:
                src = link.from_node
                while src.bl_idname == "NodeReroute" and src.inputs[0].is_linked:
                    src = src.inputs[0].links[0].from_node
                out.append((s.name, src))
    return out


def plan(tree, uids, include_upstream=True):
    """Topological order of cells to run: requested cells plus stale upstream cells."""
    order = []
    visiting = set()
    done = set()

    def visit(node, requested):
        uid = node.uid
        if uid in done:
            return
        if uid in visiting:
            raise KernelFailed(f"dependency cycle through '{node.name}'")
        visiting.add(uid)
        if include_upstream:
            for _, src in cell_inputs(node):
                if src.bl_idname == "PNCellNode" and src.cell_type == "CODE":
                    if src.is_stale(session_of(tree, src.resolved_kernel())) or src.uid in uids:
                        visit(src, False)
        visiting.discard(uid)
        done.add(uid)
        order.append(uid)

    nodes = {n.uid: n for n in tree.nodes if n.bl_idname == "PNCellNode"}
    for uid in uids:
        n = nodes.get(uid)
        if n is not None and n.cell_type == "CODE":
            visit(n, True)
    return order


def reading_order(tree, nodes):
    """Sort cells top-to-bottom, left-to-right (canvas reading order)."""
    return sorted(nodes, key=lambda n: (-round(n.location_absolute.y / 40.0), n.location_absolute.x))


# ---------------------------------------------------------------------------- jobs

class Job:
    def __init__(self, tree_name, uids):
        self.tree_name = tree_name
        self.uids = list(uids)
        self.gen = self._steps()
        self.pending = None  # Exec waiting to be submitted
        self.token = None  # token in flight
        self.finished = False
        self.current_cell = None

    def _steps(self):
        for uid in self.uids:
            tree = find_tree(self.tree_name)
            node = find_cell(tree, uid)
            if node is None:
                continue
            kname = node.resolved_kernel()
            from ..canvas.layout import sanitize_identifier

            out_var = sanitize_identifier(node.out_name) or "out"
            if out_var not in assigned_names(node.code):
                out_var = None
            self.current_cell = uid
            inputs = [(name, src.bl_idname, getattr(src, "uid", ""),
                       src.resolved_kernel() if src.bl_idname == "PNCellNode" else "",
                       src.value_path() if hasattr(src, "value_path") else None)
                      for name, src in cell_inputs(node)]
            code = node.code
            from ..render import outputs

            for name, kind, src_uid, src_kernel, path in inputs:
                if not name.isidentifier():
                    outputs.add_error_text(node, f"Input '{name}' is not a valid Python name. Rename it in the "
                                                 f"sidebar (N).")
                    self._abort_cell(uid)
                    return
                if kind == "PNCellNode":
                    if src_kernel == kname:
                        yield Exec(kname, f"{name} = __pn_out.get({src_uid!r})", silent=True)
                    else:
                        reply = yield Exec(src_kernel, "", silent=True,
                                           user_expressions={"v": f"__pn_export({src_uid!r})"})
                        ue = (reply or {}).get("user_expressions", {}).get("v", {})
                        if ue.get("status") != "ok":
                            node = find_cell(find_tree(self.tree_name), uid)
                            outputs.add_error_text(node, f"Could not transfer '{name}' from kernel '{src_kernel}': "
                                                         f"{ue.get('ename', '')}: {ue.get('evalue', '')}\n"
                                                         "Values crossing kernels must be picklable.")
                            self._abort_cell(uid)
                            return
                        data = ast.literal_eval(ue["data"]["text/plain"])
                        yield Exec(kname, f"{name} = __pn_import({data!r})", silent=True)
                elif path is not None:
                    yield Exec(kname, f"{name} = {path!r}", silent=True)
            reply = yield Exec(kname, code, cell=uid, tree=self.tree_name)
            if reply is None or reply.get("status") != "ok":
                return
            count = reply.get("execution_count", 0)
            # The output socket carries the variable it is named after, if the cell defined one,
            # otherwise the value of the cell's last expression.
            last = f"(Out.get({count}) if 'Out' in globals() else None)"
            value = f"globals().get({out_var!r})" if out_var else last
            yield Exec(kname, f"__pn_out[{uid!r}] = {value}", silent=True)
        self.current_cell = None

    def _abort_cell(self, uid):
        node = find_cell(find_tree(self.tree_name), uid)
        if node:
            node.state = "ERROR"


def run_cells(tree, uids, include_upstream=True):
    order = plan(tree, uids, include_upstream)
    if not order:
        return None
    nodes = {n.uid: n for n in tree.nodes if n.bl_idname == "PNCellNode"}
    for uid in order:
        n = nodes[uid]
        n.state = "QUEUED"
    job = Job(tree.name, order)
    JOBS.append(job)
    ensure_pump()
    return job


def cancel_jobs_for(rt, reason, keep_running=False):
    for job in list(JOBS):
        uses = job.pending is not None and job.pending.kernel == rt.name
        inflight = job.token is not None and TOKENS.get(job.token, (None, None))[1] is not None and \
            TOKENS[job.token][1].kernel == rt.name
        if uses or inflight:
            if keep_running and inflight:
                job.uids_remaining_cancel = True
                continue
            _finish_job(job, reason)
    tag_all()


def _finish_job(job, reason=None):
    job.finished = True
    if job in JOBS:
        JOBS.remove(job)
    tree = find_tree(job.tree_name)
    for uid in job.uids:
        n = find_cell(tree, uid)
        if n is not None and n.state in ("QUEUED", "RUNNING"):
            if reason and n.state == "RUNNING":
                from ..render import outputs

                outputs.add_error_text(n, f"[{reason}]")
                n.state = "ERROR"
            else:
                n.state = "IDLE" if n.state == "QUEUED" else n.state


def _advance(job, value):
    try:
        req = job.gen.send(value)
    except StopIteration:
        _finish_job(job)
        return
    except Exception as e:
        traceback.print_exc()
        tree = find_tree(job.tree_name)
        n = find_cell(tree, job.current_cell) if job.current_cell else None
        if n is not None:
            from ..render import outputs

            outputs.add_error_text(n, f"pynodes internal error: {e}")
            n.state = "ERROR"
        _finish_job(job)
        return
    job.pending = req


def _try_submit(job):
    req = job.pending
    tree = find_tree(job.tree_name)
    if tree is None:
        _finish_job(job)
        return
    try:
        rt = get_runtime(tree, req.kernel)
    except KernelFailed as e:
        n = find_cell(tree, job.current_cell)
        if n is not None:
            from ..render import outputs

            outputs.add_error_text(n, str(e))
            n.state = "ERROR"
        _finish_job(job)
        return
    if rt.state == "dead":
        n = find_cell(tree, job.current_cell)
        if n is not None:
            from ..render import outputs

            outputs.add_error_text(n, f"Kernel '{rt.name}' failed:\n{rt.error}")
            n.state = "ERROR"
        RUNTIMES.pop((tree.name, rt.name), None)
        _finish_job(job)
        return
    if rt.state == "starting" or rt.busy() or rt.boot_pending:
        return
    token = uuid.uuid4().hex
    TOKENS[token] = (job, req)
    job.token = token
    job.pending = None
    if req.cell:
        n = find_cell(tree, req.cell)
        if n is not None:
            from ..render import outputs

            outputs.clear_outputs(n)
            n.state = "RUNNING"
            n.elapsed = 0.0
            STARTED[req.cell] = time.time()
    rt.submit(token, req)


def _on_done(rt, token, reply):
    rt.inflight = None
    if rt.state == "busy":
        rt.state = "idle"
    entry = TOKENS.pop(token, None)
    if entry is None:
        return
    job, req = entry
    job.token = None
    if req.cell:
        tree = find_tree(req.tree)
        n = find_cell(tree, req.cell)
        if n is not None:
            from ..canvas.nodes import code_hash

            ok = reply.get("status") == "ok"
            n.state = "DONE" if ok else "ERROR"
            n.execution_count = reply.get("execution_count", 0) or 0
            n.elapsed = time.time() - STARTED.pop(req.cell, time.time())
            n.run_session = rt.session_id
            n.run_hash = code_hash(req.code)
            PENDING_CLEAR.discard(req.cell)
            if not ok and reply.get("status") == "aborted":
                n.state = "IDLE"
    if getattr(job, "uids_remaining_cancel", False):
        _finish_job(job)
        return
    if job.finished:
        return
    _advance(job, reply)


def _on_iopub(rt, token, msg_type, content, metadata):
    entry = TOKENS.get(token)
    if entry is None:
        return
    job, req = entry
    if not req.cell:
        return
    n = find_cell(find_tree(req.tree), req.cell)
    if n is None:
        return
    from ..render import outputs

    try:
        outputs.handle_iopub(n, msg_type, content, metadata)
    except Exception:
        traceback.print_exc()


# ---------------------------------------------------------------------------- pump

_pump_registered = False


def ensure_pump():
    global _pump_registered
    if not bpy.app.timers.is_registered(pump):
        bpy.app.timers.register(pump, first_interval=0.0, persistent=True)
    _pump_registered = True


def pump():
    changed = False
    # 1. events from kernels and renderers
    deadline = time.time() + 0.05
    while time.time() < deadline:
        try:
            src, ev = EVENTS.get_nowait()
        except queue.Empty:
            break
        changed = True
        try:
            _dispatch(src, ev)
        except Exception:
            traceback.print_exc()
    # 2. deferred in-process executions
    for rt in list(RUNTIMES.values()):
        if rt.deferred is not None and rt.state != "dead":
            try:
                rt.run_deferred()
            except Exception:
                traceback.print_exc()
            changed = True
            break  # one blocking execution per tick keeps the UI responsive
    # 3. jobs
    for job in list(JOBS):
        if job.finished:
            continue
        if job.pending is None and job.token is None:
            _advance(job, None)
            changed = True
        if job.pending is not None:
            _try_submit(job)
            changed = True
    # 4. kernels that finished booting
    for rt in list(RUNTIMES.values()):
        if rt.boot_pending and rt.state == "idle" and not rt.busy():
            rt.boot_pending = False
            if rt.language == "python":
                token = uuid.uuid4().hex
                TOKENS[token] = (_BootJob(), Exec(rt.name, PYTHON_BOOTSTRAP, silent=True))
                rt.submit(token, TOKENS[token][1])
    running = any(rt.busy() for rt in RUNTIMES.values()) or JOBS
    from ..render import video

    video.sync_nodes()
    if changed or running or video.any_playing():
        tag_all()
    if not RUNTIMES and not JOBS and EVENTS.empty() and not video.any_playing():
        return 0.25
    return 0.02 if (changed or JOBS) else (1 / 30 if video.any_playing() else 0.1)


class _BootJob:
    finished = True
    token = None


def _dispatch(src, ev):
    if src == "__render__":
        from ..render import outputs

        outputs.on_render_event(ev)
        return
    rt = BY_ID.get(src)
    if rt is None:
        return
    kind = ev[0]
    if kind == "ready":
        rt.state = "idle"
        info = ev[1] or {}
        rt.language = (info.get("language_info") or {}).get("name", "python")
    elif kind == "iopub":
        _on_iopub(rt, *ev[1:])
    elif kind == "done":
        _on_done(rt, ev[1], ev[2])
    elif kind == "aborted":
        _on_done(rt, ev[1], {"status": "error", "ename": "Aborted", "evalue": ev[2]})
    elif kind == "died":
        rt.state = "dead"
        rt.error = ev[1]
        tok = rt.inflight
        rt.inflight = None
        if tok and tok in TOKENS:
            job, req = TOKENS[tok]
            if req.cell:
                n = find_cell(find_tree(req.tree), req.cell)
                if n is not None:
                    from ..render import outputs

                    outputs.add_error_text(n, f"Kernel '{rt.name}' died:\n{ev[1]}")
            _on_done(rt, tok, {"status": "error", "ename": "KernelDied", "evalue": ev[1]})
        for job in list(JOBS):
            if job.pending is not None and job.pending.kernel == rt.name and job.tree_name == rt.tree_name:
                _try_submit(job)  # reports the failure on the waiting cell


def tag_all():
    wm = bpy.context.window_manager
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "NODE_EDITOR":
                sp = area.spaces[0]
                if getattr(sp, "tree_type", "") == "PNCanvasTree":
                    area.tag_redraw()


# ---------------------------------------------------------------------------- status text

def cell_status_text(node):
    if node.cell_type == "MARKDOWN":
        return "markdown"
    k = node.resolved_kernel()
    if node.state == "RUNNING":
        t = time.time() - STARTED.get(node.uid, time.time())
        return f"running  {t:.1f}s"
    if node.state == "QUEUED":
        return "queued"
    if node.state == "ERROR":
        return f"[{node.execution_count}]  error" if node.execution_count else "error"
    if node.execution_count:
        stale = node.run_hash and node.is_stale(session_of(node.id_data, k))
        if stale:
            return f"[{node.execution_count}]  edited, not run"
        el = f"{node.elapsed:.2f}s" if node.elapsed < 10 else f"{node.elapsed:.0f}s"
        return f"[{node.execution_count}]  {el}"
    return "not run"


def cell_status_icon(node):
    return {"RUNNING": "SORTTIME", "QUEUED": "TIME", "DONE": "CHECKMARK", "ERROR": "ERROR"}.get(node.state,
                                                                                               "DOT")


def kernel_status(tree, name):
    rt = RUNTIMES.get((tree.name, name))
    if rt is None:
        return "stopped", ""
    return rt.state, rt.error
