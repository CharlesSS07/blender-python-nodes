"""GUI test (needs a window, no screenshots): workspace template, welcome canvas, example canvas.

  blender --window-geometry 0 0 1200 800 --python tests/test_workspace.py -- [PYTHON_FOR_KERNEL]
"""
import sys
import time

import bpy

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
fails = []
bpy.context.preferences.view.show_splash = False


def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)


def step1():
    with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
        r = bpy.ops.pynodes.add_workspace()
    check(r == {"FINISHED"}, "add_workspace operator")
    bpy.app.timers.register(step2, first_interval=1.0)


def step2():
    win = bpy.context.window_manager.windows[0]
    check(win.workspace.name.startswith("Research"), f"Research workspace active ({win.workspace.name})")
    areas = win.screen.areas
    ne = [a for a in areas if a.type == "NODE_EDITOR"]
    check(len(ne) == 1 and ne[0].ui_type == "PNCanvasTree", "workspace shows one research canvas editor")
    sp = ne[0].spaces.active if ne else None
    tree = sp.node_tree if sp else None
    check(tree is not None and tree.bl_idname == "PNCanvasTree", "editor has a canvas")
    if tree:
        notes = [n for n in tree.nodes if n.bl_idname == "PNCellNode" and n.cell_type == "MARKDOWN"]
        check(len(notes) == 1 and "Research canvas" in notes[0].code, "welcome note present")
        check(all(s.hide for s in notes[0].inputs) and all(s.hide for s in notes[0].outputs),
              "note sockets hidden")
    # running it again only switches to the existing workspace
    n_ws = len(bpy.data.workspaces)
    with bpy.context.temp_override(window=win):
        bpy.ops.pynodes.add_workspace()
    check(len(bpy.data.workspaces) == n_ws, "second call reuses the workspace")
    region = next(r for r in ne[0].regions if r.type == "WINDOW")
    with bpy.context.temp_override(window=win, area=ne[0], region=region):
        r = bpy.ops.pynodes.example_canvas(run=bool(args))
    check(r == {"FINISHED"}, "example_canvas operator")
    ex = sp.node_tree
    check(ex.name.startswith("Example") and len(ex.nodes) > 20, f"example canvas shown ({len(ex.nodes)} nodes)")
    if args:
        ex.kernels["python"].python = args[0]
    state["t0"] = time.time()
    bpy.app.timers.register(step3, first_interval=1.0)


state = {}


def step3():
    import importlib

    pkg = next(m for m in sys.modules if m.endswith(".pynodes") and m.startswith("bl_ext"))
    runtime = importlib.import_module(pkg + ".kernels.runtime")
    tree = bpy.data.node_groups[[t.name for t in bpy.data.node_groups if t.name.startswith("Example")][0]]
    if args and (runtime.JOBS or any(rt.busy() for rt in runtime.RUNTIMES.values())) and time.time() - state["t0"] < 240:
        return 0.5
    if args:
        cells = [n for n in tree.nodes if n.bl_idname == "PNCellNode" and n.cell_type == "CODE"]
        bad = [(n.name, n.state, "\n".join(r.text for r in n.results)[-300:]) for n in cells if n.state != "DONE"]
        for b in bad:
            print("NOT DONE", b)
        check(not bad, f"all {len(cells)} example cells ran")
        check("Example" in bpy.data.scenes, "example built its own scene")
        check(len(bpy.data.scenes["Scene"].objects) == 3, "user scene untouched")
    print("RESULT", "OK" if not fails else f"FAILED {fails}", flush=True)
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(step1, first_interval=1.0)
