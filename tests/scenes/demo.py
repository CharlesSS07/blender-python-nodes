"""README demo canvas. Several independent workspaces on one canvas, each screenshot frames one of them.

Environment:
  PN_DEMO_ASSETS  folder with board/ (images + a video); downloads land here too
  PN_REMOTE_HOST  ssh host with a GPU (optional), PN_REMOTE_PYTHON its python with ipykernel
"""
import importlib
import os
import sys

import bpy

TITLE = "Research canvas"
ASSETS = os.environ.get("PN_DEMO_ASSETS", "")
REMOTE = os.environ.get("PN_REMOTE_HOST", "")
REMOTE_PY = os.environ.get("PN_REMOTE_PYTHON", "python3")
_pkg = next(m for m in sys.modules if m.endswith(".pynodes") and m.startswith("bl_ext"))
ops = importlib.import_module(_pkg + ".canvas.ops")
GROUPS = {}


def _cell(tree, group, code, x, y, kernel="", w=520, md=False, out=None):
    n = tree.nodes.new("PNCellNode")
    n.code = code.strip("\n")
    n.kernel = kernel
    n.width = w
    if md:
        n.cell_type = "MARKDOWN"
    if out:
        n.out_name = out
    n.location = (x, y)
    GROUPS.setdefault(group, []).append(n.name)
    return n


def _link(tree, src, dst, name):
    s = dst.inputs.new("PNSocket", name)
    dst.inputs.move(len(dst.inputs) - 1, 0)
    tree.links.new(src.outputs[0], s)


def _frame(tree, group, label, color):
    f = tree.nodes.new("NodeFrame")
    f.label = label
    f.label_size = 28
    f.use_custom_color = True
    f.color = color
    for name in GROUPS[group]:
        n = tree.nodes[name]
        loc = n.location_absolute.copy()
        n.parent = f
        n.location_absolute = loc
    GROUPS[group].append(f.name)


KNOT = '''
# Torus knot tube, built with numpy
import numpy as np
p, q, n, m, r = 2, 5, 720, 28, 0.32
t = np.linspace(0, 2 * np.pi, n, endpoint=False)
c = np.stack([(2 + np.cos(q * t)) * np.cos(p * t),
              (2 + np.cos(q * t)) * np.sin(p * t),
              -np.sin(q * t)], 1)
T = np.roll(c, -1, 0) - c
T /= np.linalg.norm(T, axis=1, keepdims=True)
N = np.cross(T, [0, 0, 1])
N /= np.linalg.norm(N, axis=1, keepdims=True)
B = np.cross(T, N)
a = np.linspace(0, 2 * np.pi, m, endpoint=False)
ring = np.cos(a)[None, :, None] * N[:, None] + np.sin(a)[None, :, None] * B[:, None]
verts = (c[:, None] + r * ring).reshape(-1, 3)
i, j = np.meshgrid(np.arange(n), np.arange(m), indexing="ij")
i2, j2 = (i + 1) % n, (j + 1) % m
faces = np.stack([i * m + j, i2 * m + j, i2 * m + j2, i * m + j2], -1).reshape(-1, 4)
mesh = dict(verts=verts, faces=faces)
print(f"{len(verts):,} vertices, {len(faces):,} quads")
'''

SCENE = '''
# Set up the Blender scene around the mesh
for o in list(D.objects):
    D.objects.remove(o)
me = D.meshes.new("knot")
me.from_pydata(mesh["verts"].tolist(), [], mesh["faces"].tolist())
me.shade_smooth()
knot = D.objects.new("Knot", me)
C.scene.collection.objects.link(knot)

mat = D.materials.new("Copper")
bsdf = mat.node_tree.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = (0.95, 0.42, 0.18, 1)
bsdf.inputs["Metallic"].default_value = 1.0
bsdf.inputs["Roughness"].default_value = 0.28
me.materials.append(mat)

cam = D.objects.new("Camera", D.cameras.new("Camera"))
cam.location = (0, -8.5, 5.2)
cam.rotation_euler = (1.03, 0, 0)
C.scene.collection.objects.link(cam)
C.scene.camera = cam
for name, rot, power in [("Key", (0.7, 0.3, 0.9), 4.0), ("Rim", (-0.9, 0.1, -2.4), 2.5)]:
    sun = D.objects.new(name, D.lights.new(name, "SUN"))
    sun.data.energy = power
    sun.rotation_euler = rot
    C.scene.collection.objects.link(sun)
C.scene.world.color = (0.03, 0.035, 0.045)
print(f"{len(D.objects)} objects:", ", ".join(o.name for o in D.objects))
'''

RENDER = '''
shot = render(engine="BLENDER_EEVEE", resolution=(960, 600), samples=32)
shot
'''

ANALYZE = '''
# Back in the python kernel: the render arrives as an array,
# the Blender object as plain vertex and face arrays
import matplotlib.pyplot as plt
lum = shot[..., :3] @ [0.2126, 0.7152, 0.0722]
v = knot["verts"]
fig, ax = plt.subplots(1, 2, figsize=(8.4, 3.2))
ax[0].hist(lum[lum > 0.02].ravel(), 80, color="#e8874a")
ax[0].set_title(f"render {shot.shape[1]}x{shot.shape[0]} luminance")
ax[1].scatter(v[:, 0], v[:, 1], s=0.05, c=v[:, 2], cmap="copper")
ax[1].set_aspect("equal")
ax[1].set_title(f"{len(v):,} vertices read back from Blender")
plt.tight_layout()
plt.show()
'''

DOWNLOAD = '''
# Download with curl, capture shell output into python
!curl -sL -o penguins.csv https://raw.githubusercontent.com/mwaskom/seaborn-data/master/penguins.csv
rows = !wc -l < penguins.csv
print("rows:", rows[0].strip())
!head -4 penguins.csv | cut -c1-70
'''

TABLE = '''
import pandas as pd
df = pd.read_csv("penguins.csv").dropna()
cols = ["bill_length_mm", "flipper_length_mm", "body_mass_g"]
df.groupby("species")[cols].mean().round(1)
'''

PLOT = '''
import matplotlib.pyplot as plt
fig, ax = plt.subplots(figsize=(6, 3.6))
for name, g in df.groupby("species"):
    ax.scatter(g.flipper_length_mm, g.body_mass_g, s=12, label=name)
ax.set_xlabel("flipper length (mm)")
ax.set_ylabel("body mass (g)")
ax.legend(frameon=False)
plt.show()
'''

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

EDGES = '''
# Image nodes pass their file path
from skimage import io, color, feature
import matplotlib.pyplot as plt
img = io.imread(coffee)
edges = feature.canny(color.rgb2gray(img), sigma=2.5)
fig, ax = plt.subplots(1, 2, figsize=(7, 2.7))
ax[0].imshow(img); ax[0].set_title("input")
ax[1].imshow(edges, cmap="gray"); ax[1].set_title(f"canny: {edges.sum():,} edge pixels")
for a in ax:
    a.axis("off")
plt.show()
'''


def build(tree, ctx):
    k = tree.kernels
    if ASSETS:
        k["python"].cwd = ASSETS
    if REMOTE:
        r = k.add()
        r.name, r.kind, r.host, r.remote_python = "gpu-box", "SSH", REMOTE, REMOTE_PY

    # ---- mesh -> blender -> render
    g = "mesh"
    _cell(tree, g, "## Mesh in numpy, object in Blender\n\nThe **python** kernel builds a mesh with numpy. "
                   "The **blender** kernel turns it into an object, lights it and renders it. "
                   "The render and the object come back to python as plain arrays.", 0, 0, md=True, w=560)
    a = _cell(tree, g, KNOT, 0, -210, kernel="python", w=560, out="mesh")
    b = _cell(tree, g, SCENE, 640, 0, kernel="blender", w=600, out="knot")
    c = _cell(tree, g, RENDER, 1320, 0, kernel="blender", w=600, out="shot")
    d = _cell(tree, g, ANALYZE, 1320, -560, kernel="python", w=600)
    _link(tree, a, b, "mesh")
    _link(tree, b, c, "knot")
    _link(tree, c, d, "shot")
    _link(tree, b, d, "knot")
    _frame(tree, g, "Procedural scene", (0.13, 0.15, 0.17))

    # ---- web data
    g = "data"
    y0 = -1300
    a = _cell(tree, g, DOWNLOAD, 0, y0, kernel="python", w=560)
    b = _cell(tree, g, TABLE, 640, y0, kernel="python", w=560, out="df")
    c = _cell(tree, g, PLOT, 1280, y0, kernel="python", w=600)
    _link(tree, a, b, "csv")
    _link(tree, b, c, "df")
    _frame(tree, g, "Download and analyze", (0.13, 0.16, 0.15))

    # ---- remote
    if REMOTE:
        g = "remote"
        y0 = -2000
        a = _cell(tree, g, REMOTE_CELL, 0, y0, kernel="gpu-box", w=640, out="walks")
        b = _cell(tree, g, REMOTE_PLOT, 720, y0, kernel="python", w=600)
        _link(tree, a, b, "walks")
        _frame(tree, g, "Remote kernel over ssh", (0.15, 0.14, 0.17))

    # ---- reference board (the same path as dropping files on the canvas)
    if ASSETS:
        g = "board"
        board = os.path.join(ASSETS, "board")
        files = [os.path.join(board, f) for f in sorted(os.listdir(board))]
        created = ops.import_paths(ctx, tree, files, (2200, 0))
        GROUPS.setdefault(g, []).extend(n.name for n in created)
        note = _cell(tree, g, "## Reference board\n\nDrop images and videos anywhere. They pack into rows "
                              "like a mood board, play inline, and link into cells as file paths.",
                     2200, 200, md=True, w=640)
        coffee = next(n for n in created if n.bl_idname == "PNImageNode" and n.image.name.startswith("coffee"))
        maxy = min(n.location_absolute.y - n.dimensions.y for n in created) if created else -800
        e = _cell(tree, g, EDGES, 2200, min(maxy, -900) - 80, kernel="python", w=700)
        _link(tree, coffee, e, "coffee")
        del note


def view(tree, ctx):
    bpy.ops.node.view_all()


def _focus(group):
    def fn(tree, ctx):
        for n in tree.nodes:
            n.select = n.name in GROUPS.get(group, [])
        bpy.ops.node.view_selected()
        for n in tree.nodes:
            n.select = False
    return fn


def after_run(tree, ctx):
    for n in tree.nodes:
        if n.bl_idname == "PNVideoNode":
            n.playing = True


def shots():
    out = [("overview", None), ("mesh", _focus("mesh")), ("data", _focus("data")), ("board", _focus("board"))]
    if REMOTE:
        out.append(("remote", _focus("remote")))
    return out
