"""Turning Jupyter iopub messages into persistent cell outputs."""

import base64
import json
import os
import re
import uuid

import bpy

from . import cache

MAX_STREAM_CHARS = 400_000
MAX_OUTPUTS = 500


def _new(node, kind):
    from ..kernels import runtime

    if node.uid in runtime.PENDING_CLEAR:
        runtime.PENDING_CLEAR.discard(node.uid)
        clear_outputs(node)
    if len(node.results) >= MAX_OUTPUTS:
        _remove_output(node, 0)
    r = node.results.add()
    r.oid = uuid.uuid4().hex[:12]
    r.kind = kind
    return r


def _remove_output(node, index):
    r = node.results[index]
    _release_image(r)
    node.results.remove(index)


def _release_image(r):
    img = r.image
    if img is not None and r.owned:
        r.image = None
        if img.users == 0:
            bpy.data.images.remove(img)


def clear_outputs(node):
    from ..kernels import runtime

    runtime.PENDING_CLEAR.discard(node.uid)
    for r in node.results:
        _release_image(r)
    node.results.clear()


_RULE = re.compile(r"^-{10,}$")
_PAD = re.compile(r"(\S)( {3,})(?=\S)")


def tidy_traceback(text):
    """IPython tracebacks are laid out for an 80+ column terminal: a dashed rule and a header padded
    with spaces to the right edge. Drop the rule and the padding so they read well in narrow cells."""
    from ..canvas import textfx

    out = []
    for line in text.split("\n"):
        if _RULE.match(textfx.strip_ansi(line).strip()):
            continue
        out.append(_PAD.sub(r"\1  ", line))
    return "\n".join(out)


def add_error_text(node, text):
    if node is None:
        return
    r = _new(node, "ERROR")
    r.text = text


def append_stream(node, name, text):
    from ..canvas import textfx

    last = node.results[-1] if len(node.results) else None
    from ..kernels import runtime

    if last is not None and last.kind == "STREAM" and last.stream == name and node.uid not in runtime.PENDING_CLEAR:
        combined = last.text + text
    else:
        last = _new(node, "STREAM")
        last.stream = name
        combined = text
    combined = textfx.process_carriage_returns(combined)
    if len(combined) > MAX_STREAM_CHARS:
        cut = combined.find("\n", len(combined) - MAX_STREAM_CHARS)
        combined = "[... output truncated ...]\n" + combined[cut + 1 if cut >= 0 else -MAX_STREAM_CHARS:]
    last.text = combined


def handle_iopub(node, msg_type, c, metadata):
    from ..kernels import runtime

    if msg_type == "stream":
        append_stream(node, c.get("name", "stdout"), c.get("text", ""))
    elif msg_type in ("display_data", "execute_result"):
        did = (c.get("transient") or {}).get("display_id", "")
        add_bundle(node, c.get("data") or {}, c.get("metadata") or {}, did)
    elif msg_type == "update_display_data":
        did = (c.get("transient") or {}).get("display_id", "")
        for i, r in enumerate(node.results):
            if did and r.display_id == did:
                _release_image(r)
                node.results.remove(i)
                add_bundle(node, c.get("data") or {}, c.get("metadata") or {}, did, index=i)
                break
    elif msg_type == "error":
        tb = c.get("traceback") or []
        r = _new(node, "ERROR")
        r.text = tidy_traceback("\n".join(tb)) if tb else f"{c.get('ename', 'Error')}: {c.get('evalue', '')}"
    elif msg_type == "clear_output":
        if c.get("wait"):
            runtime.PENDING_CLEAR.add(node.uid)
        else:
            clear_outputs(node)


def _image_from_bytes(raw, ext, name):
    path = cache.path_for(f"out-{uuid.uuid4().hex[:10]}.{ext}")
    with open(path, "wb") as f:
        f.write(raw)
    img = bpy.data.images.load(path, check_existing=False)
    img.pack()
    img.name = name
    img.filepath_raw = ""
    try:
        os.remove(path)
    except OSError:
        pass
    return img


_VIDEO_DATA = re.compile(r"<video[^>]*?(?:src=[\"'](data:video/(\w+);base64,([^\"']+))[\"']|>)", re.S)
_VIDEO_SRC = re.compile(r"<(?:video|source)[^>]*?src=[\"']([^\"']+)[\"']", re.S)


def _video_from_html(html, node):
    if "<video" not in html:
        return None
    m = re.search(r"src=[\"']data:video/(\w+);base64,([^\"']+)[\"']", html)
    if m:
        path = cache.path_for(f"video-{uuid.uuid4().hex[:10]}.{m.group(1)}")
        with open(path, "wb") as f:
            f.write(base64.b64decode(m.group(2)))
        return path
    m = _VIDEO_SRC.search(html)
    if m:
        src = m.group(1)
        if src.startswith("file://"):
            src = src[7:]
        if not os.path.isabs(src):
            from ..kernels import runtime

            base = os.path.dirname(bpy.data.filepath) if bpy.data.filepath else os.path.expanduser("~")
            tree = node.id_data
            kdef = tree.kernels.get(node.resolved_kernel())
            if kdef is not None and kdef.cwd:
                base = bpy.path.abspath(kdef.cwd)
            src = os.path.join(base, src)
        if os.path.exists(src):
            return src
    return None


def add_bundle(node, data, metadata, display_id="", index=None):
    r = None
    name_base = f"out_{node.name}"
    if "x-blender/image" in data:
        img = bpy.data.images.get(data["x-blender/image"])
        if img is not None:
            r = _new(node, "IMAGE")
            r.image = img
            r.owned = False
    elif "x-pynodes/video" in data:
        r = _new(node, "VIDEO")
        r.path = data["x-pynodes/video"]
    elif "image/png" in data or "image/jpeg" in data:
        mime = "image/png" if "image/png" in data else "image/jpeg"
        raw = base64.b64decode(data[mime])
        r = _new(node, "IMAGE")
        r.image = _image_from_bytes(raw, "png" if mime == "image/png" else "jpg", name_base)
        r.owned = True
        md = metadata.get(mime) if isinstance(metadata.get(mime), dict) else {}
        w = md.get("width")
        if w and r.image.size[0]:
            r.scale = float(w) / r.image.size[0]
        elif md.get("retina") or metadata.get("retina"):
            r.scale = 0.5
    elif "text/html" in data or "image/svg+xml" in data:
        html = data.get("text/html")
        if html is None:
            html = f"<div style='background:white;display:inline-block'>{data['image/svg+xml']}</div>"
        if isinstance(html, list):
            html = "".join(html)
        vpath = _video_from_html(html, node)
        if vpath:
            r = _new(node, "VIDEO")
            r.path = vpath
        else:
            r = _new(node, "HTML")
            r.html = html
            r.text = _plain(data)
            from . import html as html_render
            from ..canvas import htmltable

            if htmltable.parse(html) is not None:
                pass  # drawn natively, crisp at every zoom level
            elif html_render.available():
                r.pending = True
                from ..canvas import layout

                html_render.submit(r.oid, node.id_data.name, node.uid, html,
                                   int(layout.content_width(node) - 2 * layout.OUT_PAD))
            elif not r.text:
                r.text = re.sub(r"<[^>]+>", "", html)
    elif "text/markdown" in data:
        r = _new(node, "MARKDOWN")
        md = data["text/markdown"]
        r.text = "".join(md) if isinstance(md, list) else md
    elif "application/json" in data:
        r = _new(node, "TEXT")
        r.text = json.dumps(data["application/json"], indent=2)
    elif "text/latex" in data or "text/plain" in data:
        r = _new(node, "TEXT")
        r.text = _plain(data) or data.get("text/latex", "")
    if r is not None:
        r.display_id = display_id or ""
        if index is not None and index < len(node.results) - 1:
            node.results.move(len(node.results) - 1, index)


def _plain(data):
    t = data.get("text/plain", "")
    return "".join(t) if isinstance(t, list) else t


def on_render_event(ev):
    """('html', oid, tree_name, uid, png_path | None, error)"""
    from ..kernels import runtime

    if ev[0] != "html":
        return
    _, oid, tree_name, uid, path, err = ev
    node = runtime.find_cell(runtime.find_tree(tree_name), uid)
    if node is None:
        return
    for r in node.results:
        if r.oid == oid:
            r.pending = False
            if path and os.path.exists(path):
                img = bpy.data.images.load(path, check_existing=False)
                img.pack()
                img.name = f"html_{node.name}"
                img.filepath_raw = ""
                try:
                    os.remove(path)
                except OSError:
                    pass
                r.image = img
                r.owned = True
                r.scale = 0.5
            elif err:
                print("pynodes: html render failed:", err)
            break
