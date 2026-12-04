"""Close-up visual check: note, selected cell, error cell, edited cell, image node."""
import importlib
import os
import sys

import bpy

TITLE = "Look"
_pkg = next(m for m in sys.modules if m.endswith(".pynodes") and m.startswith("bl_ext"))
examples = importlib.import_module(_pkg + ".canvas.examples")
editor = importlib.import_module(_pkg + ".canvas.editor")


def build(tree, ctx):
    b = examples.Builder(tree)
    b.cell("g", "## A note\n\nNotes have no buttons or sockets. **Bold**, *italic*, `code` and lists:\n\n- one\n- two",
           0, 0, md=True, w=420)
    a = b.cell("g", "# make data\nimport numpy as np\nx = np.arange(5)\nx * 2", 480, 0, kernel="python", w=420)
    c = b.cell("g", "# on blender\nlen(D.objects)", 480, -230, kernel="blender", w=420)
    b.cell("g", "1 / 0", 0, -250, kernel="python", w=420)
    b.cell("g", "", 0, -420, w=420)
    b.link(a, c, "x")
    hd = examples.hdri_paths()
    if hd:
        b.image("g", hd[0], 960, 0, w=360)
    tree.nodes.active = a
    a.select = True


def after_run(tree, ctx):
    n = [n for n in tree.nodes if n.bl_idname == "PNCellNode" and n.code.startswith("# on blender")][0]
    editor.STATE.begin(n)
    editor.STATE.active = True
    editor.STATE.line, editor.STATE.col = 1, 5
    m = [n for n in tree.nodes if n.bl_idname == "PNCellNode" and n.code.startswith("# make data")][0]
    m.select = True
    tree.nodes.active = m
    e = [n for n in tree.nodes if n.bl_idname == "PNCellNode" and n.code == ""][0]
    e.location.y -= 260


def view(tree, ctx):
    bpy.ops.node.view_all()


def shots():
    return [("", None)]
