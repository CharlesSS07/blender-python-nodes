"""PyNodes Research Canvas: Jupyter-style cells, outputs, images and video on a 2D canvas in Blender."""

import bpy
from bpy.app.handlers import persistent

from . import prefs
from .canvas import draw, editor, nodes, ops, ui

_classes = (prefs.PNPreferences,) + nodes.classes + editor.classes + ops.classes + ui.classes


@persistent
def _on_load_pre(*_):
    from .kernels import runtime
    from .render import video

    if editor.STATE.active:
        editor.STATE.end()
    runtime.shutdown_all()
    video.stop_all()


@persistent
def _on_save_pre(*_):
    for tree in bpy.data.node_groups:
        if tree.bl_idname == nodes.TREE_ID and not tree.use_fake_user:
            tree.use_fake_user = True


@persistent
def _on_save_post(*_):
    from .kernels import runtime

    runtime.follow_saved_file()


@persistent
def _on_load_post(*_):
    for tree in bpy.data.node_groups:
        if tree.bl_idname == nodes.TREE_ID:
            tree.ensure_kernels()
            for n in tree.nodes:
                if n.bl_idname == "PNCellNode" and n.state in ("RUNNING", "QUEUED"):
                    n.state = "IDLE"
                if n.bl_idname == "PNVideoNode":
                    n.playing = False


def _prewarm():
    import threading

    from .kernels import environment

    threading.Thread(target=environment.login_env, daemon=True).start()


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    draw.register()
    ui.register()
    bpy.app.handlers.load_pre.append(_on_load_pre)
    bpy.app.handlers.load_post.append(_on_load_post)
    bpy.app.handlers.save_pre.append(_on_save_pre)
    bpy.app.handlers.save_post.append(_on_save_post)
    _prewarm()


def unregister():
    from .canvas import fonts
    from .kernels import runtime
    from .render import html, video

    if editor.STATE.active:
        editor.STATE.end()
    runtime.shutdown_all()
    video.stop_all()
    html.shutdown()
    if bpy.app.timers.is_registered(runtime.pump):
        bpy.app.timers.unregister(runtime.pump)
    for h, f in ((bpy.app.handlers.load_pre, _on_load_pre), (bpy.app.handlers.load_post, _on_load_post),
                 (bpy.app.handlers.save_pre, _on_save_pre), (bpy.app.handlers.save_post, _on_save_post)):
        if f in h:
            h.remove(f)
    ui.unregister()
    draw.unregister()
    fonts.unload()
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
