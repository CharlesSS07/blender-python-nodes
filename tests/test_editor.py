"""Headless editor test: drives the in-node editor's key handling with fake events (no window needed)."""
import importlib
import sys
import types

import bpy

pkg = next(m for m in sys.modules if m.endswith(".pynodes") and m.startswith("bl_ext"))
editor = importlib.import_module(pkg + ".canvas.editor")
textfx = importlib.import_module(pkg + ".canvas.textfx")
fails = []


def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)


tree = bpy.data.node_groups.new("E", "PNCanvasTree")
tree.ensure_kernels()
node = tree.nodes.new("PNCellNode")
node.code = "x = 1"
st = editor.STATE
st.begin(node)


class Ctx:
    window_manager = types.SimpleNamespace(clipboard="")
    area = types.SimpleNamespace(tag_redraw=lambda: None)


ctx = Ctx()
op = editor.PN_OT_edit_cell.__new__(editor.PN_OT_edit_cell) if False else None


def key(type_, unicode="", shift=False, ctrl=False, alt=False, oskey=False):
    ev = types.SimpleNamespace(type=type_, value="PRESS", unicode=unicode, shift=shift, ctrl=ctrl, alt=alt,
                               oskey=oskey)
    editor.PN_OT_edit_cell._key(FakeOp(), ctx, ev, node)


class FakeOp:
    _commit = editor.PN_OT_edit_cell._commit
    _finish = editor.PN_OT_edit_cell._finish
    _run = lambda self, c, m: None

    def report(self, *a):
        pass


def typ(s):
    for ch in s:
        if ch == "\n":
            key("RET")
        else:
            key("A", unicode=ch)


MOD = dict(oskey=True) if editor.MAC else dict(ctrl=True)
typ("0\nfor i in range(3):\nprint(i)")
check(node.code == "x = 10\nfor i in range(3):\n    print(i)", "typing + auto-indent: " + repr(node.code))
key("RET")
key("BACK_SPACE")
check(st.lines[-1] == "", "backspace removes a full indent level")
typ("done")
key("Z", **MOD)
check("done" not in node.code, "undo")
key("Z", shift=True, **MOD)
check(node.code.endswith("done"), "redo")
key("A", **MOD)
key("C", **MOD)
check(ctx.window_manager.clipboard == node.code, "select all + copy")
key("UP_ARROW", **MOD)
key("END", shift=True)
key("SLASH", **MOD)
check(node.code.startswith("# x = 10"), "toggle comment: " + repr(node.code.split(chr(10))[0]))
key("SLASH", **MOD)
check(node.code.startswith("x = 10"), "untoggle comment")
key("HOME")
key("END", shift=True)
key("X", **MOD)
check(ctx.window_manager.clipboard == "x = 10" and node.code.startswith("\nfor"), "cut selection")
key("V", **MOD)
check(node.code.startswith("x = 10\nfor"), "paste")
key("DOWN_ARROW")
key("END")
key("BACK_SPACE", **({"alt": True} if editor.MAC else {"ctrl": True}))
check(node.code.split("\n")[1] == "for i in range(3", "word backspace deletes punctuation run: " +
      repr(node.code.split("\n")[1]))
key("TAB")
check(st.lines[1].endswith("range(3    "), "tab inserts spaces")
key("ESC")
check(not st.active, "escape leaves editing")

hl = textfx.highlight("def f(x):\n    '''doc\n    more'''\n    return x + 1  # c\n!ls -la\nfiles = !ls")
check(any(c == textfx.C_FUNC and t == "f" for t, c in hl[0]), "highlight def name")
check(all(c == textfx.C_STRING for t, c in hl[2] if t.strip()), "highlight triple-quoted continuation")
check(any(c == textfx.C_COMMENT for t, c in hl[3]), "highlight comment")
check(any(t == "!" and c == textfx.C_BANG for t, c in hl[4]), "highlight shell line")
check(any(t == "!" for t, c in hl[5]), "highlight captured shell")
check(textfx.process_carriage_returns("a\rb\rc\nnext\r") == "c\nnext\r", "carriage returns")
spans = textfx.ansi_spans("\x1b[31mred\x1b[0m plain \x1b[38;5;46mg\x1b[0m", (1, 1, 1, 1))
check([t for t, c in spans] == ["red", " plain ", "g"] and spans[0][1][0] > 0.8, "ansi spans")
print("RESULT", "OK" if not fails else f"{len(fails)} FAILED: {fails}")
