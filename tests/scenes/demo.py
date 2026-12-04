"""README screenshots: the built-in example canvas (Add > Example Canvas), plus a remote kernel section.

Environment (optional): PN_REMOTE_HOST ssh host, PN_REMOTE_PYTHON its python with ipykernel.
"""
import importlib
import os
import sys

import bpy

TITLE = "Example"
REMOTE = os.environ.get("PN_REMOTE_HOST", "")
REMOTE_PY = os.environ.get("PN_REMOTE_PYTHON", "python3")
_pkg = next(m for m in sys.modules if m.endswith(".pynodes") and m.startswith("bl_ext"))
examples = importlib.import_module(_pkg + ".canvas.examples")
STATE = {}

REMOTE_CELL = '''
# Runs on the GPU box over ssh
gpus = !nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader
for g in gpus:
    print(g)
import numpy as np, time
a = np.random.rand(4000, 4000).astype(np.float32)
t = time.time(); a @ a; dt = time.time() - t
print(f"4000x4000 matmul: {dt * 1000:.0f} ms")
walks = np.cumsum(np.random.randn(64, 20000), axis=1)
'''

REMOTE_PLOT = '''
# Local python kernel, data computed remotely
import matplotlib.pyplot as plt
fig, ax = plt.subplots(figsize=(6, 3.2))
ax.plot(walks[:, ::20].T, lw=0.6, alpha=0.7)
ax.set_title(f"{walks.shape[0]} random walks computed on the remote host")
plt.show()
'''


def build(tree, ctx):
    b = examples.build_example(tree)
    if REMOTE:
        r = tree.kernels.add()
        r.name, r.kind, r.host, r.remote_python = "gpu-box", "SSH", REMOTE, REMOTE_PY
        g = "remote"
        a = b.cell(g, REMOTE_CELL, 1000, -2000, kernel="gpu-box", w=640, out="walks")
        p = b.cell(g, REMOTE_PLOT, 1720, -2000, kernel="python", w=600)
        b.link(a, p, "walks")
        b.frame(g, "Remote kernel over ssh", (0.15, 0.14, 0.17))
    STATE["groups"] = b.groups


def _focus(group):
    def fn(tree, ctx):
        names = STATE["groups"].get(group, [])
        for n in tree.nodes:
            n.select = n.name in names
        bpy.ops.node.view_selected()
        for n in tree.nodes:
            n.select = False
    return fn


def after_run(tree, ctx):
    for n in tree.nodes:
        if n.bl_idname == "PNVideoNode":
            n.playing = True


def shots():
    out = [("overview", lambda t, c: bpy.ops.node.view_all()), ("mesh", _focus("mesh")), ("data", _focus("data")), ("board", _focus("board")),
           ("shell", _focus("shell"))]
    if REMOTE:
        out.append(("remote", _focus("remote")))
    return out
