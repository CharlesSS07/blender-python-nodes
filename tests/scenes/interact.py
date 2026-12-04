"""Visual check of editing state, media nodes and overlap clipping. No simulated input."""
import importlib
import os
import sys

import bpy

TITLE = "Interact"
VIDEO = os.environ.get("PN_TEST_VIDEO", "")
IMAGE = os.environ.get("PN_TEST_IMAGE", "")
_pkg = next(m for m in sys.modules if m.endswith(".pynodes") and m.startswith("bl_ext"))
editor = importlib.import_module(_pkg + ".canvas.editor")


def build(tree, ctx):
    n = tree.nodes.new("PNCellNode")
    n.name = "target"
    n.code = "x = 10\nfor i in range(3):\n    print(i * x)\n!echo shell-from-cell"
    n.location = (0, 0)
    n.width = 460
    if VIDEO:
        v = tree.nodes.new("PNVideoNode")
        v.name = "video"
        v.filepath = VIDEO
        v.location = (520, 0)
        v.width = 420
    if IMAGE:
        i = tree.nodes.new("PNImageNode")
        i.image = bpy.data.images.load(IMAGE)
        i.location = (520, -330)
        i.width = 300
    o = tree.nodes.new("PNCellNode")
    o.name = "over"
    o.code = "# I am on top of the first cell\n'over'"
    o.location = (300, -90)
    o.width = 300


def run_order(tree):
    return [tree.nodes["target"].uid, tree.nodes["over"].uid]


def start_edit(tree, ctx):
    n = tree.nodes["target"]
    st = editor.STATE
    st.begin(n)
    st.line, st.col = 1, 18
    st.anchor = (1, 9)
    v = tree.nodes.get("video")
    if v:
        v.playing = True
    tree.nodes.active = tree.nodes["over"]
    tree.nodes["over"].select = True


def stop(tree, ctx):
    editor.STATE.end()
    v = tree.nodes.get("video")
    if v:
        v.playing = False


def shots():
    return [("edit", start_edit), ("later", lambda t, c: None), ("stopped", stop)]
