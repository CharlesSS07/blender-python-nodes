"""Geometry shared by node layout (draw_buttons), the overlay renderer and the editor.

All sizes are in node units: the unit of node.location and node.width. View
coordinates are node units * system.ui_scale; region pixels follow view2d.
"""

import math
import re

import bpy

# calibrated against Blender 5.3 node drawing (see tests/calibrate.py)
TOP_CELL = 68.0        # node top -> top of the reserved area in a cell (header, output socket, button row)
TOP_IMAGE = 46.0       # same for image nodes (header, output socket)
TOP_IMAGE_EMPTY = 68.0
TOP_VIDEO = 68.0
TOP_NOTE = 30.0        # markdown note: header only (sockets hidden, no button row); calibrated
PAD_X = 10.0           # left/right inset of node layout content

FONT = 11.0            # code / text output font size
LINE = 15.0            # code / text output line height
ADV = 0.602            # monospace advance / font size (DejaVu Sans Mono); refined at runtime
CODE_PAD = 7.0
GAP = 6.0
OUT_PAD = 6.0
MAX_OUTPUTS_DRAWN = 200


def ui_scale(context=None):
    s = (context or bpy.context).preferences.system.ui_scale
    return s if s > 0 else 1.0


def sanitize_identifier(s):
    s = re.sub(r"\W+", "_", s.strip())
    s = s.strip("_") or "x"
    if s[0].isdigit():
        s = "_" + s
    import keyword

    if keyword.iskeyword(s):
        s += "_"
    return s


def reserve(lay, height):
    """Reserve vertical space in a node layout for overlay drawing."""
    if height <= 0.5:
        return
    col = lay.column()
    col.scale_y = height / 20.0
    col.label(text="")


def content_width(node):
    return max(20.0, node.width - 2 * PAD_X)


def chars_per_line(width):
    return max(8, int((width - 2 * OUT_PAD) / (FONT * ADV)))


# ---------------------------------------------------------------------------- text measurement

_wrap_cache = {}


def wrapped_line_count(text, cpl, max_lines):
    """Number of display lines for a text output and whether it was truncated."""
    key = (len(text), hash(text[-256:]), hash(text[:256]), cpl, max_lines)
    hit = _wrap_cache.get(key)
    if hit is not None:
        return hit
    from . import textfx

    n = 0
    for line in textfx.strip_ansi(text.rstrip("\n")).split("\n"):
        n += max(1, math.ceil(len(line) / cpl)) if line else 1
    shown = min(n, max_lines)
    res = (shown + (1 if n > max_lines else 0), n)
    if len(_wrap_cache) > 4000:
        _wrap_cache.clear()
    _wrap_cache[key] = res
    return res


# ---------------------------------------------------------------------------- cell layout

def code_height(node):
    from . import editor

    if node.cell_type == "MARKDOWN" and not editor.is_editing(node):
        from . import markdown

        w = content_width(node) - 2 * CODE_PAD
        return markdown.layout(node.code or "*empty markdown cell, double-click to edit*", w).height + 2 * CODE_PAD
    if not node.show_code and not editor.is_editing(node):
        return 0.0
    n = node.code.count("\n") + 1
    return n * LINE + 2 * CODE_PAD


def output_height(node, r, width):
    kind = r.kind
    if kind == "HTML" and r.image is None and not r.pending:
        from . import htmltable

        t = htmltable.parse(r.html)
        if t is not None:
            return min(t.line_count, max(node.max_lines, 12)) * LINE + 2 * OUT_PAD + 2.0
    if kind in ("STREAM", "TEXT", "ERROR") or (kind == "HTML" and r.image is None and not r.pending):
        text = r.text if kind != "HTML" else (r.text or r.html)
        limit = node.max_lines if kind != "ERROR" else 10_000
        lines, _ = wrapped_line_count(text, chars_per_line(width), limit)
        return lines * LINE + 2 * OUT_PAD
    if kind in ("IMAGE", "HTML"):
        if r.image is None:
            return LINE + 2 * OUT_PAD
        w, h = image_display_size(r.image, r.scale, width)
        return h
    if kind == "MARKDOWN":
        from . import markdown

        return markdown.layout(r.text, width - 2 * OUT_PAD).height + 2 * OUT_PAD
    if kind == "VIDEO":
        from ..render import video

        info = video.info_for(r.path)
        if info and info.get("width"):
            w = min(width, info["width"])
            return w * info["height"] / info["width"] + LINE + OUT_PAD
        return width * 9 / 16 + LINE + OUT_PAD
    return 0.0


def image_display_size(img, scale, width):
    from ..render import exr

    iw, ih = exr.image_size(img)
    if iw <= 0 or ih <= 0:
        return width, LINE
    w = min(width, iw * (scale or 1.0))
    return w, ih * w / iw


def cell_items(node):
    """[(kind, payload, top, height)] stacked from the top of the reserved area (node units)."""
    items = []
    y = 0.0
    ch = code_height(node)
    if ch > 0:
        items.append(("CODE", None, y, ch))
        y += ch
    if node.show_output and len(node.results):
        width = content_width(node)
        for i, r in enumerate(node.results):
            if i >= MAX_OUTPUTS_DRAWN:
                break
            y += GAP
            h = output_height(node, r, width)
            items.append(("OUT", i, y, h))
            y += h
    return items, y


def cell_content_height(node):
    items, h = cell_items(node)
    return max(h, 4.0)


def image_content_height(node):
    img = node.image
    if img is None:
        return 0.0
    w = content_width(node)
    from ..render import exr

    iw, ih = exr.image_size(img)
    if iw <= 0 or ih <= 0:
        return w * 0.75
    return w * ih / iw


def video_content_height(node, info):
    w = content_width(node)
    if info and info.get("width"):
        return w * info["height"] / info["width"]
    return w * 9 / 16


def top_offset(node):
    if node.bl_idname == "PNCellNode":
        return TOP_NOTE if node.cell_type == "MARKDOWN" else TOP_CELL
    if node.bl_idname == "PNImageNode":
        return TOP_IMAGE if node.image else TOP_IMAGE_EMPTY
    if node.bl_idname == "PNVideoNode":
        return TOP_VIDEO + (22.0 if not node.filepath else 0.0)
    return 0.0


def content_origin(node):
    """(x_left, y_top) of the reserved area in node units (absolute)."""
    x, y = node.location_absolute
    return x + PAD_X, y - top_offset(node)


def cell_label(node):
    for line in node.code.split("\n"):
        s = line.strip()
        if not s:
            continue
        if node.cell_type == "MARKDOWN":
            return s.lstrip("#").strip()[:60] or "Markdown"
        if s.startswith("#"):
            return s.lstrip("#").strip()[:60] or "Cell"
        break
    return "Markdown" if node.cell_type == "MARKDOWN" else "Cell"


# ---------------------------------------------------------------------------- view transform

class ViewXf:
    """Maps node units to region pixels for the current region/view2d."""

    def __init__(self, context):
        region = context.region
        v2d = region.view2d
        self.S = ui_scale(context)
        x0, y0 = v2d.view_to_region(0.0, 0.0, clip=False)
        x1, y1 = v2d.view_to_region(100000.0, 100000.0, clip=False)
        self.sx = (x1 - x0) / 100000.0
        self.sy = (y1 - y0) / 100000.0
        self.ox = x0
        self.oy = y0
        self.k = self.S * self.sx  # pixels per node unit
        self.width = region.width
        self.height = region.height

    def pt(self, x, y):
        return x * self.S * self.sx + self.ox, y * self.S * self.sy + self.oy

    def inv(self, rx, ry):
        return (rx - self.ox) / (self.S * self.sx), (ry - self.oy) / (self.S * self.sy)

    def node_rect(self, node):
        """(x0, y0, x1, y1) region pixels, y0 = bottom."""
        x, y = node.location_absolute
        w, h = node.dimensions
        a = self.pt(x, y)
        return a[0], a[1] - h * self.sy, a[0] + w * self.sx, a[1]
