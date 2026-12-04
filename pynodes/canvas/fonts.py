"""Font loading and measurement (node units)."""

import os

import blf
import bpy

_mono = None
_ui = 0
_wcache = {}


def mono():
    global _mono
    if _mono is None or _mono < 0:
        path = os.path.join(bpy.utils.system_resource("DATAFILES", path="fonts"), "DejaVuSansMono.woff2")
        _mono = blf.load(path) if os.path.exists(path) else 0
        if _mono < 0:
            _mono = 0
    return _mono


def ui():
    return _ui


def unload():
    global _mono
    if _mono not in (None, 0, -1):
        try:
            blf.unload(os.path.join(bpy.utils.system_resource("DATAFILES", path="fonts"), "DejaVuSansMono.woff2"))
        except Exception:
            pass
    _mono = None
    _wcache.clear()


def measure(text, size, mono=False):
    """Width of text in node units at font size `size` (node units)."""
    key = (text, mono)
    w = _wcache.get(key)
    if w is None:
        fid = globals()["mono"]() if mono else _ui
        blf.size(fid, 100.0)
        if text.isspace():
            # trailing whitespace is not measured by blf: use the advance between two glyphs
            w = (blf.dimensions(fid, "a" + text + "a")[0] - blf.dimensions(fid, "aa")[0]) / 100.0
        else:
            w = blf.dimensions(fid, text)[0] / 100.0
        if len(_wcache) > 50000:
            _wcache.clear()
        _wcache[key] = w
    return w * size


def mono_advance():
    """Advance width / font size for the monospace font."""
    return measure("M" * 50, 1.0, mono=True) / 50.0
