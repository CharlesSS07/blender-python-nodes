"""GUI harness: build a canvas with a scene script, run cells, take screenshots, quit.

  BLENDER_USER_RESOURCES=<profile> blender --window-geometry 0 0 1600 1000 --python tests/gui_harness.py -- \\
      --scene tests/scenes/basic.py --out shot.png [--python-env .venv/bin/python] [--keep]

The scene script defines build(tree, ctx) and optionally view(tree, area) and shots() -> list of (name, fn).
"""

import importlib
import os
import runpy
import sys
import time

import bpy

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def arg(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


SCENE = arg("--scene")
OUT = arg("--out", "/tmp/pynodes-shot.png")
PY = arg("--python-env", "")
KEEP = "--keep" in argv
TIMEOUT = float(arg("--timeout", "240"))

pkg = next(m for m in sys.modules if m.endswith(".pynodes") and m.startswith("bl_ext"))
runtime = importlib.import_module(pkg + ".kernels.runtime")
bpy.context.preferences.view.show_splash = False
bpy.context.preferences.view.smooth_view = 0  # view changes apply at once, before the next screenshot
scene_ns = runpy.run_path(SCENE) if SCENE else {}
state = {"t0": time.time(), "phase": "setup"}


def main_area():
    win = bpy.context.window_manager.windows[0]
    return win, max(win.screen.areas, key=lambda a: a.width * a.height)


def region(area, kind="WINDOW"):
    return next(r for r in area.regions if r.type == kind)


def setup():
    win, area = main_area()
    area.type = "NODE_EDITOR"
    area.ui_type = "PNCanvasTree"
    sp = area.spaces[0]
    tree = bpy.data.node_groups.new(scene_ns.get("TITLE", "Canvas"), "PNCanvasTree")
    tree.ensure_kernels()
    if PY:
        tree.kernels["python"].python = PY
    sp.node_tree = tree
    sp.show_region_ui = scene_ns.get("SIDEBAR", False)
    sp.show_region_toolbar = False
    state["tree"] = tree.name
    with bpy.context.temp_override(window=win, area=area, region=region(area)):
        scene_ns["build"](tree, bpy.context)
    for n in tree.nodes:
        n.select = False
    bpy.app.timers.register(run, first_interval=0.3)


def run():
    tree = bpy.data.node_groups[state["tree"]]
    uids = scene_ns.get("run_order", lambda t: [n.uid for n in runtime.reading_order(
        t, [n for n in t.nodes if n.bl_idname == "PNCellNode" and n.cell_type == "CODE"])])(tree)
    if uids:
        runtime.run_cells(tree, uids, include_upstream=True)
    bpy.app.timers.register(wait, first_interval=0.5)


def busy():
    if runtime.JOBS or any(rt.busy() for rt in runtime.RUNTIMES.values()):
        return True
    tree = bpy.data.node_groups[state["tree"]]
    return any(r.pending for n in tree.nodes if n.bl_idname == "PNCellNode" for r in n.results)


def wait():
    if busy() and time.time() - state["t0"] < TIMEOUT:
        return 0.3
    win, area = main_area()
    tree = bpy.data.node_groups[state["tree"]]
    with bpy.context.temp_override(window=win, area=area, region=region(area)):
        if "after_run" in scene_ns:
            scene_ns["after_run"](tree, bpy.context)
    bpy.app.timers.register(frame_view, first_interval=0.6)
    return None


def frame_view():
    win, area = main_area()
    tree = bpy.data.node_groups[state["tree"]]
    with bpy.context.temp_override(window=win, area=area, region=region(area)):
        if "view" in scene_ns:
            scene_ns["view"](tree, bpy.context)
        else:
            bpy.ops.node.view_all()
    shots = scene_ns.get("shots", lambda: [("", None)])()
    state["shots"] = list(shots)
    bpy.app.timers.register(shoot, first_interval=1.2)


def shoot():
    win, area = main_area()
    name, fn = state["shots"].pop(0)
    if fn is not None:
        tree = bpy.data.node_groups[state["tree"]]
        with bpy.context.temp_override(window=win, area=area, region=region(area)):
            fn(tree, bpy.context)
    state["pending_name"] = name
    state["settle"] = 20
    bpy.app.timers.register(_settle, first_interval=0.1)
    return None


def _settle():
    """Keep the editor redrawing for a moment: an idle window may skip a single redraw request."""
    win, area = main_area()
    area.tag_redraw()
    for r in area.regions:
        r.tag_redraw()
    state["settle"] -= 1
    if state["settle"] > 0:
        return 0.1
    return _shoot_now()


def _shoot_now():
    win, area = main_area()
    name = state.pop("pending_name", "")
    out = OUT if not name else OUT.replace(".png", f"-{name}.png")
    with bpy.context.temp_override(window=win, area=area):
        bpy.ops.screen.screenshot_area(filepath=out)
    img = bpy.data.images.load(out)
    w, h = img.size[:]
    bpy.data.images.remove(img)
    if w < 16 or h < 16:
        # macOS gives windows on a Space nobody is looking at no drawable: nothing to capture
        print(f"SHOT-EMPTY {out} ({w}x{h}): the Blender window is not visible on screen")
    print("SHOT", out)
    if state["shots"]:
        bpy.app.timers.register(shoot, first_interval=0.3)
        return None
    if not KEEP:
        bpy.app.timers.register(_quit, first_interval=0.2)
    return None


def _quit():
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(setup, first_interval=0.5)
