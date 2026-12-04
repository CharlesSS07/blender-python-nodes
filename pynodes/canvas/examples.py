"""Example content: the welcome note for new canvases and a filled-in example canvas.

The example builds its Blender scene in a separate scene called "Example", so it never touches the
user's own scenes. Downloads and generated files go to the extension's cache folder.
"""

import os

import bpy

WELCOME = """## Research canvas
Each box is a **cell**. Double-click code to edit it, **Shift+Enter** runs it, **Esc** stops editing.

The colored strip under a cell's title is its **kernel**: *python* runs in a separate Python process, *blender* runs inside Blender with `bpy`. Pick another kernel in the cell's row or add kernels (local, Jupyter, ssh) in the sidebar (N).

Drag from a cell's output socket to another cell's `+ input` to pass a value. Drop images, videos, notebooks or data files anywhere on the canvas.

Shift+Alt+A adds a cell. **Add > Example Canvas** shows a filled-in canvas."""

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
# Build a Blender scene around the mesh, lit by the HDRI
scene = D.scenes.get("Example") or D.scenes.new("Example")
for o in list(scene.collection.objects):
    D.objects.remove(o)
me = D.meshes.new("knot")
me.from_pydata(mesh["verts"].tolist(), [], mesh["faces"].tolist())
me.shade_smooth()
knot = D.objects.new("Knot", me)
scene.collection.objects.link(knot)

mat = D.materials.new("Copper")
bsdf = mat.node_tree.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = (0.95, 0.42, 0.18, 1)
bsdf.inputs["Metallic"].default_value = 1.0
bsdf.inputs["Roughness"].default_value = 0.25
me.materials.append(mat)

cam = D.objects.new("Camera", D.cameras.new("Camera"))
cam.location = (0, -8.5, 5.2)
cam.rotation_euler = (1.03, 0, 0)
scene.collection.objects.link(cam)
scene.camera = cam

scene.world = scene.world or D.worlds.new("Example")
nt = scene.world.node_tree
env = nt.nodes.get("HDRI") or nt.nodes.new("ShaderNodeTexEnvironment")
env.name = "HDRI"
env.image = D.images.load(hdri, check_existing=True)
nt.links.new(env.outputs["Color"], nt.nodes["Background"].inputs["Color"])
print(f"scene '{scene.name}':", ", ".join(o.name for o in scene.collection.objects))
'''

RENDER = '''
# Render the example scene with EEVEE
shot = render(D.scenes["Example"], engine="BLENDER_EEVEE", resolution=(960, 600), samples=32)
shot
'''

ANALYZE = '''
# Back in python: render and object arrive as arrays
# (the image as pixels, the mesh as vertex and face arrays)
import matplotlib.pyplot as plt
lum = shot[..., :3] @ [0.2126, 0.7152, 0.0722]
v = knot["verts"]
fig, ax = plt.subplots(1, 2, figsize=(8.4, 3.2))
ax[0].hist(lum.ravel(), 80, color="#e8874a")
ax[0].set_title(f"render {shot.shape[1]}x{shot.shape[0]}, luminance")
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
# Summary table
import pandas as pd
df = pd.read_csv("penguins.csv").dropna()
cols = ["bill_length_mm", "flipper_length_mm", "body_mass_g"]
df.groupby("species")[cols].mean().round(1)
'''

PLOT = '''
# Scatter by species
import matplotlib.pyplot as plt
fig, ax = plt.subplots(figsize=(6, 3.6))
for name, g in df.groupby("species"):
    ax.scatter(g.flipper_length_mm, g.body_mass_g, s=12, label=name)
ax.set_xlabel("flipper length (mm)")
ax.set_ylabel("body mass (g)")
ax.legend(frameon=False)
plt.show()
'''

VIDEO = '''
# Shell out to ffmpeg, then show the video inline
import os, shutil
from IPython.display import Video
if shutil.which("ffmpeg"):
    !ffmpeg -loglevel error -y -f lavfi -i "mandelbrot=size=640x360:rate=30:end_scale=0.01" -t 6 -pix_fmt yuv420p zoom.mp4
    !ls -lh zoom.mp4 | awk '{print $5, $9}'
    display(Video(os.path.abspath("zoom.mp4")))
else:
    print("ffmpeg is not installed, so this cell has nothing to show")
'''

LOAD_HDRI = '''
# Blender reads EXR, which plain python cannot.
# The image reaches python as a float array.
sky = D.images.load(hdri, check_existing=True)
sky
'''

EXPOSURE = '''
# Dynamic range of the HDRI
import numpy as np
import matplotlib.pyplot as plt
rgb = sky[..., :3]
lum = rgb @ [0.2126, 0.7152, 0.0722]
fig, ax = plt.subplots(1, 2, figsize=(8, 2.6))
ax[0].imshow(np.clip(rgb / (1 + rgb), 0, 1))
ax[0].set_title("tone mapped")
ax[0].axis("off")
ax[1].hist(np.log2(lum[lum > 0]), 100, color="#5aa0f0")
ax[1].set_title(f"{np.log2(lum.max() / lum[lum > 0].min()):.1f} stops of range")
ax[1].set_xlabel("log2 luminance")
plt.tight_layout()
plt.show()
'''


def hdri_paths():
    d = os.path.join(bpy.utils.system_resource("DATAFILES"), "studiolights", "world")
    if not os.path.isdir(d):
        return []
    return [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".exr")]


def work_dir():
    from ..render import cache

    d = os.path.join(os.path.dirname(cache.path_for("x")), "example")
    os.makedirs(d, exist_ok=True)
    return d


class Builder:
    def __init__(self, tree, origin=(0.0, 0.0)):
        self.tree = tree
        self.ox, self.oy = origin
        self.groups = {}

    def cell(self, group, code, x, y, kernel="", w=560, md=False, out=None):
        n = self.tree.nodes.new("PNCellNode")
        n.code = code.strip("\n")
        n.kernel = kernel
        n.width = w
        if md:
            n.cell_type = "MARKDOWN"
        if out:
            n.out_name = out
        n.location = (self.ox + x, self.oy + y)
        n.select = False
        self.groups.setdefault(group, []).append(n.name)
        return n

    def link(self, src, dst, name):
        s = dst.inputs.new("PNSocket", name)
        add = [i for i, x in enumerate(dst.inputs) if x.bl_idname == "PNAddSocket"]
        if add:
            dst.inputs.move(add[0], len(dst.inputs) - 1)
        self.tree.links.new(src.outputs[0], s)

    def image(self, group, path, x, y, w=420):
        n = self.tree.nodes.new("PNImageNode")
        n.image = bpy.data.images.load(path, check_existing=True)
        n.width = w
        n.location = (self.ox + x, self.oy + y)
        n.select = False
        self.groups.setdefault(group, []).append(n.name)
        return n

    def frame(self, group, label, color):
        f = self.tree.nodes.new("NodeFrame")
        f.label = label
        f.label_size = 28
        f.use_custom_color = True
        f.color = color
        f.select = False
        for name in self.groups[group]:
            n = self.tree.nodes[name]
            loc = n.location_absolute.copy()
            n.parent = f
            n.location_absolute = loc
        self.groups[group].append(f.name)
        return f


def add_welcome(tree, loc=(0.0, 0.0)):
    b = Builder(tree, loc)
    note = b.cell("welcome", WELCOME, 0, 0, md=True, w=620)
    first = b.cell("welcome", "", 0, -330, w=620)
    return note, first


def build_example(tree, origin=(0.0, 0.0)):
    """Fill a canvas with the example workspaces. Returns the Builder (groups of node names)."""
    tree.ensure_kernels()
    wd = work_dir()
    for k in tree.kernels:
        if k.kind == "PYTHON" and not k.cwd:
            k.cwd = wd
    b = Builder(tree, origin)
    hdris = hdri_paths()
    forest = next((p for p in hdris if os.path.basename(p) == "forest.exr"), hdris[0] if hdris else None)

    # ---- welcome
    b.cell("intro", WELCOME, -760, 0, md=True, w=620)

    # ---- mesh -> blender -> render -> python
    g = "mesh"
    b.cell(g, "## Mesh in numpy, object in Blender\n\nThe **python** kernel builds a mesh with numpy. The "
              "**blender** kernel turns it into an object in a scene of its own, lights it with an HDRI and "
              "renders it. The render and the object come back to python as plain arrays.", 0, 0, md=True)
    knot = b.cell(g, KNOT, 0, -180, kernel="python", out="mesh")
    scene = b.cell(g, SCENE, 640, 0, kernel="blender", w=620, out="knot")
    if forest:
        h = b.image(g, forest, 640, -720, w=620)
        b.link(h, scene, "hdri")
    shot = b.cell(g, RENDER, 1340, 0, kernel="blender", w=640, out="shot")
    ana = b.cell(g, ANALYZE, 1340, -620, kernel="python", w=640)
    b.link(knot, scene, "mesh")
    b.link(scene, shot, "knot")
    b.link(shot, ana, "shot")
    b.link(scene, ana, "knot")
    b.frame(g, "Procedural scene", (0.13, 0.15, 0.17))

    # ---- web data
    g = "data"
    y0 = -1300
    a = b.cell(g, DOWNLOAD, 0, y0, kernel="python")
    t = b.cell(g, TABLE, 640, y0, kernel="python", out="df")
    p = b.cell(g, PLOT, 1340, y0, kernel="python", w=640)
    b.link(a, t, "csv")
    b.link(t, p, "df")
    b.frame(g, "Download and analyze", (0.13, 0.16, 0.15))

    # ---- shell + video
    g = "shell"
    y0 = -2000
    b.cell(g, VIDEO, 0, y0, kernel="python", w=900)
    b.frame(g, "Shell commands and video", (0.15, 0.15, 0.13))

    # ---- reference board: every HDRI that ships with Blender
    if hdris:
        g = "board"
        x0 = 2300
        b.cell(g, "## Reference board\n\nImages and videos dropped on the canvas pack into rows like a mood "
                  "board. Linked into a cell, an image passes its file path.", x0, 0, md=True, w=760)
        cols, w, gap = 3, 520, 30
        rows_y = -170
        nodes = []
        for i, path in enumerate(hdris):
            r, c = divmod(i, cols)
            nodes.append(b.image(g, path, x0 + c * (w + gap), rows_y - r * (w / 2 + 90), w=w))
        last_y = rows_y - ((len(hdris) - 1) // cols + 1) * (w / 2 + 90) - 40
        load = b.cell(g, LOAD_HDRI, x0, last_y, kernel="blender", w=720, out="sky")
        exp_ = b.cell(g, EXPOSURE, x0 + 800, last_y, kernel="python", w=820)
        src = next((n for n in nodes if n.image.name.startswith("sunset")), nodes[0])
        b.link(src, load, "hdri")
        b.link(load, exp_, "sky")
        b.frame(g, "Reference board", (0.14, 0.14, 0.17))
    return b
