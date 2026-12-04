"""Native rendering of HTML tables (pandas DataFrames and similar) without a browser."""

import html.parser

MAX_COL_CHARS = 36
MAX_ROWS = 400


class _TableParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.rows = None
        self.cell = None
        self.cell_header = False
        self.in_head = False
        self.span = 1
        self.after = []
        self.depth = 0
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self.skip += 1
        elif tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.rows = []
        elif self.depth == 1 and tag == "thead":
            self.in_head = True
        elif self.depth == 1 and tag == "tr":
            self.rows.append({"head": self.in_head, "cells": []})
        elif self.depth == 1 and tag in ("td", "th"):
            self.cell = []
            self.cell_header = tag == "th"
            self.span = 1
            for k, v in attrs:
                if k == "colspan":
                    try:
                        self.span = max(1, min(int(v), 50))
                    except ValueError:
                        pass
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.skip = max(0, self.skip - 1)
        elif tag == "table":
            if self.depth == 1 and self.rows is not None:
                self.tables.append(self.rows)
                self.rows = None
            self.depth = max(0, self.depth - 1)
        elif self.depth == 1 and tag == "thead":
            self.in_head = False
        elif self.depth == 1 and tag in ("td", "th") and self.cell is not None:
            text = " ".join("".join(self.cell).split())
            if self.rows:
                self.rows[-1]["cells"].append((text, self.cell_header))
                for _ in range(self.span - 1):
                    self.rows[-1]["cells"].append(("", self.cell_header))
            self.cell = None

    def handle_data(self, data):
        if self.skip:
            return
        if self.cell is not None:
            self.cell.append(data)
        elif self.depth == 0 and data.strip():
            self.after.append(data.strip())


class Table:
    def __init__(self, rows, widths, note):
        self.rows = rows  # [(is_head_row, [(text, is_header)])]
        self.widths = widths  # chars per column
        self.note = note

    @property
    def line_count(self):
        return len(self.rows) + (1 if self.note else 0)


_cache = {}


def parse(src):
    """Return a Table for HTML that is essentially one table, else None."""
    hit = _cache.get(src)
    if hit is not None or src in _cache:
        return hit
    table = None
    try:
        p = _TableParser()
        p.feed(src)
        p.close()
        if len(p.tables) == 1 and p.tables[0]:
            raw = p.tables[0]
            ncol = max(len(r["cells"]) for r in raw)
            rows = []
            for r in raw[:MAX_ROWS]:
                cells = r["cells"] + [("", False)] * (ncol - len(r["cells"]))
                rows.append((r["head"], cells))
            widths = [0] * ncol
            for _, cells in rows:
                for i, (t, _) in enumerate(cells):
                    widths[i] = max(widths[i], min(len(t), MAX_COL_CHARS))
            note = " ".join(p.after)
            if len(raw) > MAX_ROWS:
                note = (note + f"  (showing {MAX_ROWS} of {len(raw)} rows)").strip()
            table = Table(rows, widths, note)
    except Exception:
        table = None
    if len(_cache) > 300:
        _cache.clear()
    _cache[src] = table
    return table


def cell_text(t, width, right):
    if len(t) > width:
        t = t[:max(1, width - 1)] + "…"
    return t.rjust(width) if right else t.ljust(width)


def is_number(t):
    try:
        float(t.replace(",", ""))
        return True
    except ValueError:
        return t.lower() in ("nan", "none", "inf", "-inf", "nat", "true", "false")
