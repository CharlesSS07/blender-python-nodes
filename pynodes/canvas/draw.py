"""Overlay renderer for the canvas: code, outputs, images and video drawn inside nodes.

Runs as a POST_PIXEL draw handler on the node editor. Each node's content is
clipped (with scissor rectangles) to the part not covered by nodes drawn above
it, so overlapping nodes look right.
"""

import math
import time

import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from . import editor, fonts, htmltable, layout, markdown, textfx
from .layout import CODE_PAD, FONT, LINE, OUT_PAD

_handle = None
_shaders = {}

BG_CODE = (0.118, 0.129, 0.153, 1.0)
BG_CODE_EDIT = (0.125, 0.137, 0.165, 1.0)
BG_OUT = (0.098, 0.102, 0.114, 1.0)
BG_ERR = (0.20, 0.09, 0.10, 1.0)
BG_STDERR = (0.16, 0.11, 0.09, 1.0)
EDIT_BORDER = (0.33, 0.55, 0.95, 1.0)
SEL_COLOR = (0.24, 0.32, 0.48, 1.0)
CARET = (0.53, 0.75, 1.0, 1.0)
TEXT = (0.80, 0.82, 0.86, 1.0)
DIM = (0.50, 0.53, 0.58, 1.0)
STATE_COLORS = {
    "IDLE": (0.35, 0.37, 0.41, 1.0),
    "QUEUED": (0.85, 0.70, 0.30, 1.0),
    "RUNNING": (0.33, 0.62, 1.0, 1.0),
    "DONE": (0.35, 0.72, 0.42, 1.0),
    "ERROR": (0.90, 0.35, 0.35, 1.0),
}
MIN_TEXT_PX = 4.0

# Python nodes cannot set a header color (Node.color_tag is read-only), so the overlay paints it.
HEADER_H = 20.0  # node units
HEADER_COLORS = {
    "CODE": (0.215, 0.235, 0.275, 1.0),
    "MARKDOWN": (0.235, 0.225, 0.285, 1.0),
    "PNImageNode": (0.175, 0.250, 0.255, 1.0),
    "PNVideoNode": (0.200, 0.215, 0.300, 1.0),
    "ERROR": (0.440, 0.180, 0.190, 1.0),
    "RUNNING": (0.190, 0.270, 0.400, 1.0),
}
HEADER_TEXT = (0.90, 0.91, 0.93, 1.0)


def shader(name):
    s = _shaders.get(name)
    if s is None:
        s = _shaders[name] = gpu.shader.from_builtin(name)
    return s


# ---------------------------------------------------------------------------- primitives

class Rects:
    """Accumulates colored (rounded) rectangles and draws them in one batch."""

    def __init__(self):
        self.pos = []
        self.col = []

    def add(self, x0, y0, x1, y1, color, r=0.0):
        if x1 <= x0 or y1 <= y0:
            return
        r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
        if r < 1.0:
            self.pos += [(x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1)]
            self.col += [color] * 6
            return
        # center cross + 4 corner fans
        self.add(x0 + r, y0, x1 - r, y1, color)
        self.add(x0, y0 + r, x0 + r, y1 - r, color)
        self.add(x1 - r, y0 + r, x1, y1 - r, color)
        seg = 5
        for cx, cy, a0 in ((x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180), (x1 - r, y0 + r, 270)):
            for i in range(seg):
                t0 = math.radians(a0 + 90 * i / seg)
                t1 = math.radians(a0 + 90 * (i + 1) / seg)
                self.pos += [(cx, cy), (cx + r * math.cos(t0), cy + r * math.sin(t0)),
                             (cx + r * math.cos(t1), cy + r * math.sin(t1))]
                self.col += [color] * 3

    def tri(self, a, b, c, color):
        self.pos += [a, b, c]
        self.col += [color] * 3

    def outline(self, x0, y0, x1, y1, color, w=1.5):
        self.add(x0, y0, x1, y0 + w, color)
        self.add(x0, y1 - w, x1, y1, color)
        self.add(x0, y0, x0 + w, y1, color)
        self.add(x1 - w, y0, x1, y1, color)

    def draw(self):
        if not self.pos:
            return
        sh = shader("FLAT_COLOR")
        batch_for_shader(sh, "TRIS", {"pos": self.pos, "color": self.col}).draw(sh)


def draw_texture(tex, x0, y0, x1, y1, linear=True):
    sh = shader("IMAGE_SCENE_LINEAR_TO_REC709_SRGB" if linear else "IMAGE")
    b = batch_for_shader(sh, "TRI_FAN", {"pos": ((x0, y0), (x1, y0), (x1, y1), (x0, y1)),
                                         "texCoord": ((0, 0), (1, 0), (1, 1), (0, 1))})
    sh.bind()
    sh.uniform_sampler("image", tex)
    b.draw(sh)


# ---------------------------------------------------------------------------- clipping

def subtract(rect, cut):
    """rect minus cut -> up to 4 rects. Rects are (x0, y0, x1, y1)."""
    ax0, ay0, ax1, ay1 = rect
    bx0, by0, bx1, by1 = cut
    if bx0 >= ax1 or bx1 <= ax0 or by0 >= ay1 or by1 <= ay0:
        return [rect]
    out = []
    if by1 < ay1:
        out.append((ax0, by1, ax1, ay1))
    if by0 > ay0:
        out.append((ax0, ay0, ax1, by0))
    y0, y1 = max(ay0, by0), min(ay1, by1)
    if bx0 > ax0:
        out.append((ax0, y0, bx0, y1))
    if bx1 < ax1:
        out.append((bx1, y0, ax1, y1))
    return [r for r in out if r[2] - r[0] > 0.5 and r[3] - r[1] > 0.5]


def intersect(a, b):
    r = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return r if r[2] > r[0] and r[3] > r[1] else None


class Clip:
    """Draw a callable once per visible piece, with the scissor set to that piece."""

    def __init__(self, base, pieces):
        self.base = base  # scissor box of the region (x, y, w, h) in framebuffer coords
        self.pieces = pieces

    def run(self, bounds, fn):
        for p in self.pieces:
            r = intersect(p, bounds) if bounds else p
            if r is None:
                continue
            x = int(math.floor(self.base[0] + r[0]))
            y = int(math.floor(self.base[1] + r[1]))
            w = int(math.ceil(r[2] - r[0])) + 1
            h = int(math.ceil(r[3] - r[1])) + 1
            gpu.state.scissor_set(x, y, max(w, 0), max(h, 0))
            fn()


def draw_order(tree):
    """Approximate Blender's node draw order: unselected, then selected, active last."""
    active = tree.nodes.active
    nodes = [n for n in tree.nodes if n.bl_idname not in ("NodeFrame",)]
    return [n for n in nodes if not n.select] + [n for n in nodes if n.select and n != active] + \
        ([active] if active is not None and active.select and active.bl_idname != "NodeFrame" else [])


# ---------------------------------------------------------------------------- main

def draw_canvas():
    ctx = bpy.context
    sp = ctx.space_data
    if sp is None or getattr(sp, "tree_type", "") != layout_tree_id() or sp.edit_tree is None:
        return
    tree = sp.edit_tree
    region = ctx.region
    xf = layout.ViewXf(ctx)
    base = gpu.state.scissor_get()
    region_rect = (0.0, 0.0, float(region.width), float(region.height))

    # overlapping UI regions (sidebar, toolbar, headers with transparency) hide canvas content
    covers = []
    for r in ctx.area.regions:
        if r.type in ("UI", "TOOLS", "HEADER", "TOOL_HEADER", "ASSET_SHELF") and r.width > 1 and r.height > 1:
            cx0 = r.x - region.x
            cy0 = r.y - region.y
            covers.append((cx0, cy0, cx0 + r.width, cy0 + r.height))

    nodes = draw_order(tree)
    rects = [xf.node_rect(n) for n in nodes]
    gpu.state.blend_set("ALPHA")
    gpu.state.scissor_test_set(True)
    try:
        for i, n in enumerate(nodes):
            if n.bl_idname not in ("PNCellNode", "PNImageNode", "PNVideoNode") or n.hide:
                continue
            nr = intersect(rects[i], region_rect)
            if nr is None:
                continue
            pieces = [nr]
            for j in range(i + 1, len(nodes)):
                rj = rects[j]
                if nodes[j].bl_idname == "NodeReroute" or intersect(rj, nr) is None:
                    continue
                pieces = [q for p in pieces for q in subtract(p, rj)]
                if not pieces or len(pieces) > 24:
                    break
            for c in covers:
                pieces = [q for p in pieces for q in subtract(p, c)]
            if not pieces:
                continue
            clip = Clip(base, pieces)
            try:
                draw_header(n, xf, clip, rects[i])
                if n.bl_idname == "PNCellNode":
                    draw_cell(n, xf, clip)
                elif n.bl_idname == "PNImageNode":
                    draw_image_node(n, xf, clip)
                else:
                    draw_video_node(n, xf, clip)
            except Exception:
                import traceback

                traceback.print_exc()
    finally:
        gpu.state.scissor_set(*base)
        gpu.state.blend_set("NONE")


def header_color(node):
    if node.bl_idname == "PNCellNode":
        if node.state in ("ERROR", "RUNNING"):
            return HEADER_COLORS[node.state]
        return HEADER_COLORS[node.cell_type]
    return HEADER_COLORS.get(node.bl_idname, HEADER_COLORS["CODE"])


def draw_header(node, xf, clip, rect):
    k = xf.k
    x0, _, x1, y1 = rect
    hh = HEADER_H * k
    if hh < 3:
        return
    hx0, hx1, hy1 = x0 - 1.0, x1 + 1.0, y1 + 1.5
    hy0 = y1 - hh
    col = header_color(node)
    rects = Rects()
    rad = min(4.0 * k, hh / 2)
    rects.add(hx0, hy0, hx1, hy1, col, r=rad)
    rects.add(hx0, hy0, hx1, hy0 + rad, col)  # square bottom corners
    if node.select:
        # repaint Blender's selection outline that the header now covers
        active = node.id_data.nodes.active == node
        th = bpy.context.preferences.themes[0].node_editor
        oc = (*(th.node_active if active else th.node_selected)[:3], 1.0)
        w = 1.5
        rects.add(hx0, hy1 - w, hx1, hy1, oc)
        rects.add(hx0, hy0, hx0 + w, hy1, oc)
        rects.add(hx1 - w, hy0, hx1, hy1, oc)
    # collapse chevron, where Blender draws its own
    ccx, ccy, s = x0 + 11.0 * k, y1 - hh / 2, 3.2 * k
    if s >= 1.5:
        rects.tri((ccx - s, ccy + s * 0.55), (ccx + s, ccy + s * 0.55), (ccx, ccy - s * 0.65), (0.78, 0.80, 0.84, 1.0))
    label = node.draw_label() if hasattr(node, "draw_label") else ""
    label = label or node.label or node.name
    px = 11.0 * k
    fid = fonts.ui()

    def paint():
        rects.draw()
        if px >= MIN_TEXT_PX:
            blf.size(fid, px)
            blf.color(fid, *HEADER_TEXT)
            avail = hx1 - (x0 + 22 * k) - 8 * k
            text = label
            if blf.dimensions(fid, text)[0] > avail:
                while text and blf.dimensions(fid, text + "…")[0] > avail:
                    text = text[:-1]
                text = text.rstrip() + "…" if text else ""
            blf.position(fid, x0 + 22 * k, ccy - px * 0.36, 0)
            blf.draw(fid, text)

    clip.run((hx0, hy0, hx1, hy1), paint)


def layout_tree_id():
    from .nodes import TREE_ID

    return TREE_ID


# ---------------------------------------------------------------------------- cells

def draw_cell(node, xf, clip):
    k = xf.k
    cx, cy = layout.content_origin(node)
    width = layout.content_width(node)
    items, total = layout.cell_items(node)
    x0, _ = xf.pt(cx, 0)
    x1, _ = xf.pt(cx + width, 0)
    font_px = FONT * k
    editing = editor.is_editing(node)
    for kind, payload, top, h in items:
        _, ytop = xf.pt(0, cy - top)
        _, ybot = xf.pt(0, cy - top - h)
        if ytop < 0 or ybot > xf.height:
            continue
        box = (x0, ybot, x1, ytop)
        if kind == "CODE":
            _draw_code(node, xf, clip, box, editing, font_px)
        else:
            _draw_output(node, node.results[payload], xf, clip, box, font_px)


def _code_text_origin(box, k):
    bar = 4.0 * k
    return box[0] + bar + CODE_PAD * k, box[3] - CODE_PAD * k


def _draw_code(node, xf, clip, box, editing, font_px):
    k = xf.k
    rects = Rects()
    rad = 4 * k
    rects.add(*box, BG_CODE_EDIT if editing else BG_CODE, rad)
    rects.add(box[0], box[1], box[0] + 3.0 * k, box[3], STATE_COLORS.get(node.state, STATE_COLORS["IDLE"]),
              min(rad, 1.5 * k))
    if node.state == "RUNNING":
        # animated sweep on the state bar
        t = time.time() % 1.2 / 1.2
        hh = box[3] - box[1]
        yy = box[3] - t * hh
        rects.add(box[0], max(box[1], yy - 0.25 * hh), box[0] + 3.0 * k, yy, (0.75, 0.88, 1.0, 1.0))
    if editing:
        rects.outline(*box, EDIT_BORDER, max(1.0, 1.2 * k))
    tx, ty = _code_text_origin(box, k)
    if node.cell_type == "MARKDOWN" and not editing:
        clip.run(box, rects.draw)
        lay = markdown.layout(node.code or "*empty markdown cell, double-click to edit*",
                              (box[2] - box[0]) / k - 2 * CODE_PAD - 4.0)
        clip.run(box, lambda: _draw_markdown(lay, tx, ty, k, xf, right=box[2] - CODE_PAD * k))
        return
    cw = _mono_cw(font_px)
    lines = textfx.highlight_cached(node.code)
    if editing:
        st = editor.STATE
        for (l0, c0, l1, c1) in st.selection_line_ranges():
            ly = ty - l0 * LINE * k
            rects.add(tx + c0 * cw, ly - LINE * k, tx + c1 * cw + (cw * 0.5 if l1 else 0), ly, SEL_COLOR)
        if st.caret_visible():
            ly = ty - st.line * LINE * k
            rects.add(tx + st.col * cw - 0.5, ly - LINE * k + 1.5 * k, tx + st.col * cw + max(1.5, 1.2 * k),
                      ly - 1.5 * k, CARET)
    if font_px < MIN_TEXT_PX:
        _greek(rects, lines, tx, ty, cw, LINE * k, box)
        clip.run(box, rects.draw)
        return
    clip.run(box, rects.draw)
    fid = fonts.mono()

    def text():
        blf.size(fid, font_px)
        base_off = (LINE - (LINE - FONT) / 2 - FONT * 0.23) * k
        for i, spans in enumerate(lines):
            ly = ty - i * LINE * k
            if ly < 0:
                break
            if ly - LINE * k > xf.height:
                continue
            x = tx
            for t, c in spans:
                blf.color(fid, *c)
                blf.position(fid, x, ly - base_off, 0)
                blf.draw(fid, t)
                x += len(t) * cw
    clip.run(box, text)


def _greek(rects, lines, tx, ty, cw, lh, box):
    """Zoomed far out: draw each span as a colored bar instead of text."""
    for i, spans in enumerate(lines):
        ly = ty - i * lh
        if ly < box[1]:
            break
        x = tx
        for t, c in spans:
            n = len(t)
            stripped = t.lstrip()
            lead = n - len(stripped)
            if stripped.strip():
                rects.add(x + lead * cw, ly - lh * 0.72, x + (lead + len(stripped.rstrip())) * cw, ly - lh * 0.3,
                          (c[0], c[1], c[2], 0.55))
            x += n * cw


_cw_cache = {}


def _mono_cw(px):
    key = round(px, 2)
    v = _cw_cache.get(key)
    if v is None:
        fid = fonts.mono()
        blf.size(fid, max(px, 1.0))
        v = blf.dimensions(fid, "M" * 40)[0] / 40.0
        if px < 1.0:
            v *= px
        if len(_cw_cache) > 512:
            _cw_cache.clear()
        _cw_cache[key] = v
        if px > 8:
            layout.ADV = v / px
    return v


def _place_spans(ln, tx, k, scale):
    """Pixel x of each drawable span. Runs are chained on their real rendered widths, because glyph
    widths at small pixel sizes do not scale linearly from the layout measurement."""
    out = []
    prev = None
    for s in ln.spans:
        px = s.size * k * scale
        if px < MIN_TEXT_PX:
            continue
        fid = fonts.mono() if s.mono else fonts.ui()
        blf.size(fid, px)
        x = tx + s.x * k * scale
        space = fonts.measure(" ", s.size) * k * scale
        if prev is not None:
            ps, pend = prev
            layout_gap = s.x - (ps.x + fonts.measure(ps.text, ps.size, ps.mono))
            expected = fonts.measure(" ", s.size) if s.space_before else 0.0
            if abs(layout_gap - expected) < 0.5:
                x = pend + (space if s.space_before else 0.0)
            else:
                x = max(x, pend + space)
        end = x + blf.dimensions(fid, s.text)[0]
        out.append((s, fid, px, x))
        prev = (s, end)
    return out, (prev[1] if prev else tx)


def _draw_markdown(lay, tx, ty, k, xf, right=None):
    rects = Rects()
    for ln in lay.lines:
        y = ty - ln.y * k
        if ln.rule:
            rects.add(tx, y - ln.height * k, tx + 2000 * k, y - (ln.height - 1.2) * k, markdown.C_RULE)
        if ln.block_bg == "code":
            rects.add(tx, y - ln.height * k, tx + 4000 * k, y, (0.15, 0.16, 0.19, 1.0))
        elif ln.block_bg == "quote":
            rects.add(tx, y - ln.height * k, tx + 3 * k, y, (0.35, 0.40, 0.48, 1.0))
    rects.draw()
    for ln in lay.lines:
        y = ty - ln.y * k
        if y < 0 or y - ln.height * k > xf.height:
            continue
        placed, end = _place_spans(ln, tx, k, 1.0)
        if right is not None and end > right and end > tx:
            # rendered wider than laid out: shrink this line slightly so it fits
            placed, end = _place_spans(ln, tx, k, max(0.6, (right - tx) / (end - tx)))
        for s, fid, px, x in placed:
            blf.size(fid, px)
            blf.color(fid, *s.color)
            base = (ln.height - (ln.height - s.size) / 2 - s.size * 0.22) * k
            blf.position(fid, x, y - base, 0)
            blf.draw(fid, s.text)


def _draw_output(node, r, xf, clip, box, font_px):
    k = xf.k
    kind = r.kind
    if kind in ("IMAGE", "HTML") and r.image is not None:
        w, h = layout.image_display_size(r.image, r.scale, (box[2] - box[0]) / k)
        ib = (box[0], box[3] - h * k, box[0] + w * k, box[3])
        _draw_image(r.image, ib, clip)
        return
    if kind == "VIDEO":
        _draw_video(r.path, box, clip, k, xf, playing_key=r.oid)
        return
    if kind == "MARKDOWN":
        rects = Rects()
        rects.add(*box, BG_OUT, 3 * k)
        clip.run(box, rects.draw)
        lay = markdown.layout(r.text, (box[2] - box[0]) / k - 2 * OUT_PAD)
        clip.run(box, lambda: _draw_markdown(lay, box[0] + OUT_PAD * k, box[3] - OUT_PAD * k, k, xf,
                                             right=box[2] - OUT_PAD * k))
        return
    if kind == "HTML" and r.image is None and not r.pending:
        t = htmltable.parse(r.html)
        if t is not None:
            _draw_table(node, t, xf, clip, box, font_px)
            return
    # text-like
    if kind == "HTML":
        text = "rendering HTML..." if r.pending else (r.text or r.html)
    else:
        text = r.text
    bg = BG_ERR if kind == "ERROR" else (BG_STDERR if r.stream == "stderr" else BG_OUT)
    rects = Rects()
    rects.add(*box, bg, 3 * k)
    clip.run(box, rects.draw)
    if font_px < MIN_TEXT_PX:
        return
    cpl = layout.chars_per_line((box[2] - box[0]) / k)
    limit = node.max_lines if kind != "ERROR" else 10_000
    lines = _text_lines(text.rstrip("\n").rstrip("\r"), cpl, limit, kind)
    fid = fonts.mono()
    cw = _mono_cw(font_px)
    tx = box[0] + OUT_PAD * k
    ty = box[3] - OUT_PAD * k

    def draw_text():
        blf.size(fid, font_px)
        base_off = (LINE - (LINE - FONT) / 2 - FONT * 0.23) * k
        for i, spans in enumerate(lines):
            ly = ty - i * LINE * k
            if ly < 0:
                break
            if ly - LINE * k > xf.height:
                continue
            x = tx
            for t, c in spans:
                blf.color(fid, *c)
                blf.position(fid, x, ly - base_off, 0)
                blf.draw(fid, t)
                x += len(t) * cw

    clip.run(box, draw_text)


T_HEAD = (0.93, 0.94, 0.96, 1.0)
T_INDEX = (0.62, 0.66, 0.72, 1.0)
T_CELL = (0.82, 0.84, 0.88, 1.0)


def _draw_table(node, t, xf, clip, box, font_px):
    k = xf.k
    rects = Rects()
    rects.add(*box, BG_OUT, 3 * k)
    nrows = min(len(t.rows), max(node.max_lines, 12) - (1 if t.note else 0))
    tx = box[0] + OUT_PAD * k
    ty = box[3] - OUT_PAD * k
    lh = LINE * k
    cw = _mono_cw(font_px)
    head_rows = sum(1 for h, cells in t.rows[:nrows] if h)
    body_i = 0
    for i, (is_head, cells) in enumerate(t.rows[:nrows]):
        y = ty - i * lh
        if not is_head:
            if body_i % 2 == 1:
                rects.add(box[0] + 2 * k, y - lh, box[2] - 2 * k, y, (0.13, 0.14, 0.16, 1.0))
            body_i += 1
    if head_rows:
        yb = ty - head_rows * lh
        rects.add(tx, yb - 0.5 * k, box[2] - OUT_PAD * k, yb + 0.5 * k, (0.33, 0.35, 0.40, 1.0))
    clip.run(box, rects.draw)
    if font_px < MIN_TEXT_PX:
        return
    fid = fonts.mono()
    starts = []
    acc = 0
    for w in t.widths:
        starts.append(acc)
        acc += w + 2

    def text():
        blf.size(fid, font_px)
        base_off = (LINE - (LINE - FONT) / 2 - FONT * 0.23) * k
        for i, (is_head, cells) in enumerate(t.rows[:nrows]):
            y = ty - i * lh
            if y < 0 or y - lh > xf.height:
                continue
            for j, (val, is_th) in enumerate(cells):
                if not val:
                    continue
                color = T_HEAD if is_head else (T_INDEX if is_th else T_CELL)
                s = htmltable.cell_text(val, t.widths[j], right=not (is_th and not is_head))
                blf.color(fid, *color)
                blf.position(fid, tx + starts[j] * cw, y - base_off, 0)
                blf.draw(fid, s)
        if t.note:
            y = ty - nrows * lh
            blf.color(fid, *DIM)
            blf.position(fid, tx, y - base_off, 0)
            blf.draw(fid, t.note + (f"  ({len(t.rows) - nrows} more rows)" if len(t.rows) > nrows else ""))

    clip.run(box, text)


_lines_cache = {}


def _text_lines(text, cpl, limit, kind):
    key = (len(text), hash(text[-512:]), hash(text[:256]), cpl, limit, kind)
    hit = _lines_cache.get(key)
    if hit is not None:
        return hit
    default = (0.94, 0.66, 0.62, 1.0) if kind == "ERROR" else TEXT
    out = []
    for raw in text.split("\n"):
        spans = textfx.ansi_spans(raw.replace("\t", "    "), default)
        wrapped = textfx.wrap_spans(spans, cpl) if spans else [[]]
        out.extend(wrapped)
    if len(out) > limit:
        hidden = len(out) - limit
        out = [[(f"... {hidden} earlier lines hidden (sidebar: Max Output Lines)", DIM)]] + out[-limit:]
    if len(_lines_cache) > 1000:
        _lines_cache.clear()
    _lines_cache[key] = out
    return out


def _draw_image(img, ib, clip):
    try:
        tex = gpu.texture.from_image(img)
    except Exception:
        return
    linear = not img.is_float or True
    clip.run(ib, lambda: draw_texture(tex, *ib, linear=linear))


def _draw_video(path, box, clip, k, xf, playing_key=None, node=None):
    from ..render import video

    info = video.info_for(path)
    w_units = (box[2] - box[0]) / k
    if info and info.get("width"):
        w = min(w_units, info["width"]) if node is None else w_units
        h = w * info["height"] / info["width"]
    else:
        w, h = w_units, w_units * 9 / 16
    vb = (box[0], box[3] - h * k, box[0] + w * k, box[3])
    p = video.player(path) if path else None
    tex = p.gpu_texture() if p and info and not info.get("error") else None
    rects = Rects()
    rects.add(*vb, (0.05, 0.05, 0.06, 1.0))
    clip.run(vb, rects.draw)
    if tex is not None:
        clip.run(vb, lambda: draw_texture(tex, *vb, linear=False))
    over = Rects()
    if p is not None and info and info.get("duration"):
        frac = min(1.0, p.position / info["duration"])
        over.add(vb[0], vb[1], vb[0] + (vb[2] - vb[0]) * frac, vb[1] + max(2.0, 2.5 * k), (0.38, 0.69, 0.94, 0.9))
    if p is None or not p.playing:
        cx, cy = (vb[0] + vb[2]) / 2, (vb[1] + vb[3]) / 2
        s = min(28 * k, (vb[2] - vb[0]) / 6)
        over.add(cx - s, cy - s, cx + s, cy + s, (0, 0, 0, 0.45), s)
        tri = [(cx - s * 0.35, cy - s * 0.5), (cx + s * 0.55, cy), (cx - s * 0.35, cy + s * 0.5)]
        over.pos += tri
        over.col += [(1, 1, 1, 0.9)] * 3
    clip.run(vb, over.draw)
    if box[3] - vb[1] < (box[3] - box[1]) and node is None:
        # caption line under cell video outputs
        if k * FONT >= MIN_TEXT_PX:
            fid = fonts.ui()

            def cap():
                blf.size(fid, 10.5 * k)
                blf.color(fid, *DIM)
                blf.position(fid, vb[0], vb[1] - 12 * k, 0)
                blf.draw(fid, video.status_text(path, info) + "   (double-click to play/pause)")

            clip.run(box, cap)


# ---------------------------------------------------------------------------- media nodes

def draw_image_node(node, xf, clip):
    img = node.image
    if img is None:
        return
    cx, cy = layout.content_origin(node)
    w = layout.content_width(node)
    h = layout.image_content_height(node)
    x0, y1 = xf.pt(cx, cy)
    x1, y0 = xf.pt(cx + w, cy - h)
    _draw_image(img, (x0, y0, x1, y1), clip)


def draw_video_node(node, xf, clip):
    from ..render import video

    path = node.abspath()
    if not path:
        return
    cx, cy = layout.content_origin(node)
    w = layout.content_width(node)
    info = video.info_for(path)
    h = layout.video_content_height(node, info)
    x0, y1 = xf.pt(cx, cy)
    x1, y0 = xf.pt(cx + w, cy - h)
    _draw_video(path, (x0, y0, x1, y1), clip, xf.k, xf, node=node)


# ---------------------------------------------------------------------------- hit testing

def hit_test(context, mx, my):
    """What is under region pixel (mx, my)? -> (node, kind, payload) or (None, None, None).

    kind: 'CODE' | 'OUT' | 'IMAGE' | 'VIDEO' | 'NODE'"""
    sp = context.space_data
    tree = sp.edit_tree
    if tree is None:
        return None, None, None
    xf = layout.ViewXf(context)
    for n in reversed(draw_order(tree)):
        if n.hide:
            continue
        r = xf.node_rect(n)
        if not (r[0] <= mx <= r[2] and r[1] <= my <= r[3]):
            continue
        ux, uy = xf.inv(mx, my)
        cx, cy = layout.content_origin(n)
        if n.bl_idname == "PNCellNode":
            items, _ = layout.cell_items(n)
            for kind, payload, top, h in items:
                if cy - top - h <= uy <= cy - top and cx <= ux <= cx + layout.content_width(n):
                    return n, kind, payload
        elif n.bl_idname == "PNImageNode":
            return n, "IMAGE", None
        elif n.bl_idname == "PNVideoNode":
            return n, "VIDEO", None
        return n, "NODE", None
    return None, None, None


def code_position(context, node, mx, my):
    """Region pixel -> (line, col) inside a cell's code area."""
    xf = layout.ViewXf(context)
    k = xf.k
    items, _ = layout.cell_items(node)
    cx, cy = layout.content_origin(node)
    for kind, payload, top, h in items:
        if kind != "CODE":
            continue
        x0, ytop = xf.pt(cx, cy - top)
        x1, ybot = xf.pt(cx + layout.content_width(node), cy - top - h)
        tx, ty = _code_text_origin((x0, ybot, x1, ytop), k)
        cw = _mono_cw(FONT * k)
        line = int((ty - my) // (LINE * k))
        col = int(round((mx - tx) / cw)) if cw > 0 else 0
        return max(0, line), max(0, col)
    return 0, 0


# ---------------------------------------------------------------------------- registration

def register():
    global _handle
    if _handle is None:
        _handle = bpy.types.SpaceNodeEditor.draw_handler_add(draw_canvas, (), "WINDOW", "POST_PIXEL")


def unregister():
    global _handle
    if _handle is not None:
        bpy.types.SpaceNodeEditor.draw_handler_remove(_handle, "WINDOW")
        _handle = None
    _shaders.clear()
