"""Small markdown renderer: headings, paragraphs, lists, quotes, code blocks, rules, and
inline bold / italic / code / links. Lays out into lines of styled spans (node units)."""

import re

from . import fonts

BODY = 12.5
H_SIZES = {1: 22.0, 2: 18.0, 3: 15.5, 4: 13.5, 5: 12.5, 6: 12.0}
C_TEXT = (0.84, 0.86, 0.89, 1.0)
C_HEAD = (0.95, 0.96, 0.98, 1.0)
C_BOLD = (1.0, 1.0, 1.0, 1.0)
C_ITALIC = (0.80, 0.82, 0.88, 1.0)
C_CODE = (0.898, 0.753, 0.482, 1.0)
C_LINK = (0.380, 0.686, 0.937, 1.0)
C_QUOTE = (0.60, 0.64, 0.70, 1.0)
C_RULE = (0.35, 0.37, 0.41, 1.0)


class Span:
    __slots__ = ("x", "text", "color", "size", "mono", "bg", "space_before")

    def __init__(self, x, text, color, size, mono=False, bg=None, space_before=False):
        self.x, self.text, self.color, self.size, self.mono, self.bg = x, text, color, size, mono, bg
        self.space_before = space_before


class Line:
    __slots__ = ("y", "height", "spans", "rule", "block_bg", "indent")

    def __init__(self, y, height):
        self.y, self.height, self.spans, self.rule, self.block_bg, self.indent = y, height, [], False, None, 0.0


class Layout:
    def __init__(self):
        self.lines = []
        self.height = 0.0


# underscore emphasis only at word boundaries (CommonMark): snake_case_names stay as they are
_INLINE = re.compile(r"(\*\*[^*]+\*\*|(?<![0-9A-Za-z])__[^_]+__(?![0-9A-Za-z])|`[^`]+`|\*[^*]+\*|"
                     r"(?<![0-9A-Za-z])_[^_\s][^_]*_(?![0-9A-Za-z])|\[[^\]]+\]\([^)]+\))")


def _inline_tokens(text):
    out = []
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], "text"))
        t = m.group(0)
        if t.startswith("**") or t.startswith("__"):
            out.append((t[2:-2], "bold"))
        elif t.startswith("`"):
            out.append((t[1:-1], "code"))
        elif t.startswith("["):
            label = t[1:t.index("]")]
            out.append((label, "link"))
        else:
            out.append((t[1:-1], "italic"))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], "text"))
    return out


def _blocks(src):
    lines = src.split("\n")
    i = 0
    blocks = []
    para = []

    def flush():
        if para:
            blocks.append(("p", " ".join(s.strip() for s in para)))
            para.clear()

    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if s.startswith("```"):
            flush()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            blocks.append(("code", "\n".join(code)))
        elif not s:
            flush()
        elif re.match(r"^#{1,6}\s", s):
            flush()
            level = len(s) - len(s.lstrip("#"))
            blocks.append(("h", level, s[level:].strip()))
        elif re.match(r"^(\*\s*\*\s*\*|-\s*-\s*-|_\s*_\s*_)[\s*_-]*$", s):
            flush()
            blocks.append(("hr",))
        elif re.match(r"^([-*+]|\d+[.)])\s+", s):
            flush()
            indent = (len(ln) - len(ln.lstrip())) // 2
            m = re.match(r"^([-*+]|\d+[.)])\s+(.*)$", s)
            bullet = "•" if m.group(1) in "-*+" else m.group(1)
            blocks.append(("li", indent, bullet, m.group(2)))
        elif s.startswith(">"):
            flush()
            blocks.append(("quote", s.lstrip(">").strip()))
        else:
            para.append(ln)
        i += 1
    flush()
    return blocks


def _flow(lay, tokens, x0, width, size, base_color, y, line_h, indent=0.0, first_prefix=None):
    """Word-wrap inline tokens into lines starting at y. Returns new y."""
    line = Line(y, line_h)
    line.indent = indent
    x = x0
    if first_prefix:
        t, c, w = first_prefix
        line.spans.append(Span(x0 - w, t, c, size))
    space = False
    for text, style in tokens:
        mono = style == "code"
        color = {"text": base_color, "bold": C_BOLD, "italic": C_ITALIC, "code": C_CODE, "link": C_LINK}[style]
        words = re.split(r"(\s+)", text)
        for w in words:
            if not w:
                continue
            if w.isspace():
                if x > x0:
                    space = True
                continue
            sw = fonts.measure(" ", size, mono=False) if space and x > x0 else 0.0
            ww = fonts.measure(w, size, mono=mono)
            if x + sw + ww > x0 + width and x > x0:
                lay.lines.append(line)
                y += line_h
                line = Line(y, line_h)
                line.indent = indent
                x = x0
                sw = 0.0
            last = line.spans[-1] if line.spans else None
            if last is not None and last.color == color and last.mono == mono and abs(
                    last.x + fonts.measure(last.text, size, mono) - x) < 0.01:
                # same style continues: one string, so the font spaces it at draw time
                last.text += (" " if sw else "") + w
            else:
                line.spans.append(Span(x + sw, w, color, size, mono, (0.2, 0.22, 0.26, 1.0) if mono else None,
                                       space_before=bool(sw)))
            x += sw + ww
            space = False
    lay.lines.append(line)
    return y + line_h


_cache = {}


def layout(src, width):
    key = (src, round(width, 1))
    hit = _cache.get(key)
    if hit is not None:
        return hit
    lay = Layout()
    y = 0.0
    first = True
    for b in _blocks(src):
        kind = b[0]
        if not first:
            y += 6.0
        first = False
        if kind == "h":
            size = H_SIZES[b[1]]
            y = _flow(lay, _inline_tokens(b[2]), 0.0, width, size, C_HEAD, y, size * 1.35)
            if b[1] <= 2:
                ln = Line(y + 1.0, 3.0)
                ln.rule = True
                lay.lines.append(ln)
                y += 5.0
        elif kind == "p":
            y = _flow(lay, _inline_tokens(b[1]), 0.0, width, BODY, C_TEXT, y, BODY * 1.45)
        elif kind == "li":
            ind = 16.0 + 16.0 * b[1]
            bw = fonts.measure(b[2] + " ", BODY, mono=False)
            y = _flow(lay, _inline_tokens(b[3]), ind, width - ind, BODY, C_TEXT, y, BODY * 1.45,
                      first_prefix=(b[2], C_TEXT, bw))
            y -= 4.0
        elif kind == "quote":
            start = len(lay.lines)
            y = _flow(lay, _inline_tokens(b[1]), 12.0, width - 12.0, BODY, C_QUOTE, y, BODY * 1.45)
            for ln in lay.lines[start:]:
                ln.block_bg = "quote"
        elif kind == "code":
            size = 11.0
            lh = 15.0
            y += 2.0
            for cl in b[1].split("\n"):
                ln = Line(y, lh)
                ln.block_bg = "code"
                ln.spans.append(Span(8.0, cl, C_CODE, size, True))
                lay.lines.append(ln)
                y += lh
            y += 2.0
        elif kind == "hr":
            ln = Line(y + 4.0, 2.0)
            ln.rule = True
            lay.lines.append(ln)
            y += 10.0
    lay.height = max(y, BODY * 1.45)
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = lay
    return lay
