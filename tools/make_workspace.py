"""Generate pynodes/data/workspace.blend: a "Research" workspace with one Research Canvas editor.

  BLENDER_USER_RESOURCES=<profile with pynodes installed> blender --factory-startup \\
      --window-geometry 0 0 1400 900 --python tools/make_workspace.py

--factory-startup keeps user add-ons out, so the script enables the extension itself.
"""
import os
import sys

import bpy

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pynodes", "data", "workspace.blend")


def step():
    win = bpy.context.window_manager.windows[0]
    screen = win.screen
    areas = sorted(screen.areas, key=lambda a: a.width * a.height)
    if len(areas) > 1:
        with bpy.context.temp_override(window=win, screen=screen, area=areas[0]):
            bpy.ops.screen.area_close()
        return 0.2
    area = areas[0]
    area.type = "NODE_EDITOR"
    area.ui_type = "PNCanvasTree"
    sp = area.spaces.active
    sp.show_region_ui = True
    sp.show_region_toolbar = False
    win.workspace.name = "Research"
    with bpy.context.temp_override(window=win, screen=screen):
        bpy.ops.workspace.delete_all_others()
    bpy.app.timers.register(save, first_interval=0.5)
    return None


def save():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    for coll in (bpy.data.meshes, bpy.data.cameras, bpy.data.lights, bpy.data.materials):
        for d in list(coll):
            coll.remove(d)
    bpy.data.orphans_purge(do_recursive=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(OUT), compress=True, copy=True)
    print("WROTE", os.path.abspath(OUT), os.path.getsize(OUT))
    bpy.ops.wm.quit_blender()


def start():
    mod = next((m for m in bpy.context.preferences.addons.keys() if m.endswith(".pynodes")), None)
    if mod is None:
        import addon_utils

        addon_utils.enable("bl_ext.user_default.pynodes", default_set=True)
    win = bpy.context.window_manager.windows[0]
    win.workspace = bpy.data.workspaces["Layout"]
    bpy.app.timers.register(step, first_interval=0.5)


bpy.context.preferences.view.show_splash = False
bpy.app.timers.register(start, first_interval=0.5)
