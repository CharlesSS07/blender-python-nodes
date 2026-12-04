"""Syntax highlighting (Python + IPython shell/magic lines) and ANSI color parsing."""

import builtins
import keyword
import re

# One Dark palette
C_PLAIN = (0.671, 0.698, 0.749, 1.0)
C_KEYWORD = (0.776, 0.471, 0.867, 1.0)
C_BUILTIN = (0.337, 0.714, 0.761, 1.0)
C_STRING = (0.596, 0.765, 0.475, 1.0)
C_COMMENT = (0.45, 0.50, 0.57, 1.0)
C_NUMBER = (0.820, 0.604, 0.400, 1.0)
C_FUNC = (0.380, 0.686, 0.937, 1.0)
C_CLASS = (0.898, 0.753, 0.482, 1.0)
C_SELF = (0.878, 0.424, 0.459, 1.0)
C_DECOR = (0.898, 0.753, 0.482, 1.0)
C_SHELL = (0.898, 0.753, 0.482, 1.0)
C_BANG = (0.878, 0.424, 0.459, 1.0)
C_OP = (0.60, 0.65, 0.72, 1.0)

KEYWORDS = set(keyword.kwlist) | {"match", "case", "type", "_"} - {"True", "False", "None"}
CONSTANTS = {"True", "False", "None", "Ellipsis", "NotImplemented"}
BUILTINS = {n for n in dir(builtins) if not n.startswith("_")} - CONSTANTS

_TOKEN = re.compile(r"""
    (?P<comment>\#.*)
  | (?P<string>(?:[rRbBuUfF]{0,2})(?:'''|\"\"\"|'(?:\\.|[^'\\])*'?|"(?:\\.|[^"\\])*"?))
  | (?P<number>\b(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*\.?[\d_]*(?:[eE][+-]?\d+)?j?|\.\d[\d_]*(?:[eE][+-]?\d+)?j?)\b)
  | (?P<decor>^\s*@[\w\.]+)
  | (?P<name>[A-Za-z_]\w*)
  | (?P<op>[^\sA-Za-z_0-9])
  | (?P<ws>\s+)
""", re.VERBOSE)


def highlight(code):
    """Return a list of lines; each line is a list of (text, color). Handles multi-line strings."""
    lines_out = []
    in_triple = None  # the quote string while inside a triple-quoted string
    prev_name = None
    for line in code.split("\n"):
        spans = []
        pos = 0
        if in_triple:
            end = line.find(in_triple)
            if end < 0:
                lines_out.append([(line, C_STRING)])
                continue
            spans.append((line[:end + 3], C_STRING))
            pos = end + 3
            in_triple = None
        else:
            stripped = line.lstrip()
            indent = line[:len(line) - len(stripped)]
            m = re.match(r"^([A-Za-z_][\w\.\[\]'\", ]*?\s*=\s*)!(.*)$", stripped)
            if stripped.startswith("!") or stripped.startswith("%") or m:
                if m:
                    lines_out.append([(indent, C_PLAIN), (m.group(1), C_PLAIN), ("!", C_BANG),
                                      (m.group(2), C_SHELL)])
                elif stripped.startswith("!"):
                    lines_out.append([(indent, C_PLAIN), ("!", C_BANG), (stripped[1:], C_SHELL)])
                else:
                    word = stripped.split(" ", 1)
                    lines_out.append([(indent, C_PLAIN), (word[0], C_KEYWORD)] +
                                     ([(" " + word[1], C_SHELL)] if len(word) > 1 else []))
                continue
        while pos < len(line):
            m = _TOKEN.match(line, pos)
            if not m:
                spans.append((line[pos:], C_PLAIN))
                break
            kind = m.lastgroup
            text = m.group(kind)
            if kind == "string":
                body = text.lstrip("rRbBuUfF")
                if body in ("'''", '"""'):
                    q = body
                    end = line.find(q, m.end())
                    if end < 0:
                        spans.append((line[pos:], C_STRING))
                        in_triple = q
                        pos = len(line)
                        continue
                    text = line[pos:end + 3]
                    spans.append((text, C_STRING))
                    pos = end + 3
                    continue
                spans.append((text, C_STRING))
            elif kind == "comment":
                spans.append((text, C_COMMENT))
            elif kind == "number":
                spans.append((text, C_NUMBER))
            elif kind == "decor":
                spans.append((text, C_DECOR))
            elif kind == "name":
                if prev_name == "def":
                    color = C_FUNC
                elif prev_name == "class":
                    color = C_CLASS
                elif text in KEYWORDS:
                    color = C_KEYWORD
                elif text in CONSTANTS:
                    color = C_NUMBER
                elif text in ("self", "cls"):
                    color = C_SELF
                elif text in BUILTINS:
                    color = C_BUILTIN
                elif line[m.end():m.end() + 1] == "(":
                    color = C_FUNC
                else:
                    color = C_PLAIN
                spans.append((text, color))
                prev_name = text
                pos = m.end()
                continue
            elif kind == "op":
                spans.append((text, C_OP))
            else:
                spans.append((text, C_PLAIN))
            if kind != "ws":
                prev_name = None
            pos = m.end()
        lines_out.append(_merge(spans))
    return lines_out


def _merge(spans):
    out = []
    for t, c in spans:
        if not t:
            continue
        if out and out[-1][1] == c:
            out[-1] = (out[-1][0] + t, c)
        else:
            out.append((t, c))
    return out


_hl_cache = {}


def highlight_cached(code):
    r = _hl_cache.get(code)
    if r is None:
        if len(_hl_cache) > 2000:
            _hl_cache.clear()
        r = _hl_cache[code] = highlight(code)
    return r


# ---------------------------------------------------------------------------- ANSI

_ANSI = re.compile(r"\x1b\[([0-9;]*)m")
_ANSI_ANY = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

ANSI16 = [
    (0.30, 0.32, 0.36), (0.878, 0.424, 0.459), (0.596, 0.765, 0.475), (0.898, 0.753, 0.482),
    (0.380, 0.686, 0.937), (0.776, 0.471, 0.867), (0.337, 0.714, 0.761), (0.80, 0.82, 0.86),
    (0.45, 0.48, 0.53), (0.95, 0.50, 0.53), (0.70, 0.86, 0.58), (0.96, 0.83, 0.56),
    (0.50, 0.76, 0.98), (0.86, 0.58, 0.95), (0.45, 0.82, 0.86), (1.0, 1.0, 1.0),
]


def strip_ansi(text):
    return _ANSI_ANY.sub("", text)


def _xterm256(n):
    if n < 16:
        return ANSI16[n]
    if n < 232:
        n -= 16
        lv = [0, 95, 135, 175, 215, 255]
        return (lv[n // 36] / 255, lv[(n // 6) % 6] / 255, lv[n % 6] / 255)
    g = (8 + (n - 232) * 10) / 255
    return (g, g, g)


def ansi_spans(line, default):
    """Split one line with ANSI SGR codes into [(text, color)]."""
    spans = []
    color = default
    bold = False
    pos = 0
    line = re.sub(r"\x1b\[[0-9;?]*[A-LN-Za-ln-z]", "", line)  # drop non-color escapes
    for m in _ANSI.finditer(line):
        if m.start() > pos:
            spans.append((line[pos:m.start()], color))
        codes = [int(c) if c else 0 for c in m.group(1).split(";")] if m.group(1) else [0]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0:
                color, bold = default, False
            elif c == 1:
                bold = True
            elif 30 <= c <= 37:
                color = ANSI16[c - 30 + (8 if bold else 0)] + (1.0,)
            elif 90 <= c <= 97:
                color = ANSI16[c - 90 + 8] + (1.0,)
            elif c == 39:
                color = default
            elif c == 38 and i + 1 < len(codes):
                if codes[i + 1] == 5 and i + 2 < len(codes):
                    color = _xterm256(codes[i + 2]) + (1.0,)
                    i += 2
                elif codes[i + 1] == 2 and i + 4 < len(codes):
                    color = (codes[i + 2] / 255, codes[i + 3] / 255, codes[i + 4] / 255, 1.0)
                    i += 4
            i += 1
        pos = m.end()
    if pos < len(line):
        spans.append((line[pos:], color))
    return [s for s in spans if s[0]]


def wrap_spans(spans, cpl):
    """Hard-wrap a list of (text, color) spans at cpl characters. Returns list of lines."""
    lines = [[]]
    n = 0
    for text, color in spans:
        while text:
            room = cpl - n
            if room <= 0:
                lines.append([])
                n = 0
                room = cpl
            chunk = text[:room]
            lines[-1].append((chunk, color))
            n += len(chunk)
            text = text[room:]
    return lines


def process_carriage_returns(text):
    """Apply \\r semantics (progress bars overwrite the current line)."""
    if "\r" not in text:
        return text
    text = text.replace("\r\n", "\n")
    out = []
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if "\r" in line:
            pending = line.endswith("\r") and i == len(lines) - 1
            parts = line.split("\r")
            # last non-empty segment wins; a trailing \r is kept so the next write overwrites the line
            segs = [p for p in parts if p]
            line = (segs[-1] if segs else "") + ("\r" if pending else "")
        out.append(line)
    return "\n".join(out)
