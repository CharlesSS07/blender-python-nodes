"""Header, sidebar panels, Add menu entries and keymaps."""

import bpy

from .nodes import TREE_ID
from .ops import ENV_STATUS, canvas_poll

STATE_ICONS = {"stopped": "RADIOBUT_OFF", "starting": "SORTTIME", "idle": "RADIOBUT_ON", "busy": "PLAY",
               "dead": "ERROR"}


def draw_header(self, context):
    sp = context.space_data
    if getattr(sp, "tree_type", "") != TREE_ID:
        return
    layout = self.layout
    if sp.edit_tree is None:
        layout.operator("pynodes.new_canvas", icon="ADD")
        layout.operator("pynodes.example_canvas", icon="FILE_BLEND")
        return
    from ..kernels import runtime

    tree = sp.edit_tree
    row = layout.row(align=True)
    progress = runtime.job_progress(tree)
    if progress:
        done, total = progress
        row.operator("pynodes.run_all", text=f"Running {done + 1}/{total}", icon="SORTTIME")
    else:
        row.operator("pynodes.run_all", text="Run All", icon="PLAY")
    row.operator("pynodes.interrupt", text="", icon="PAUSE")
    row.operator("pynodes.restart_kernel", text="", icon="FILE_REFRESH")
    row = layout.row(align=True)
    row.operator("pynodes.add_cell", text="", icon="CONSOLE").cell_type = "CODE"
    row.operator("pynodes.add_cell", text="", icon="TEXT").cell_type = "MARKDOWN"
    row.operator("pynodes.import_files", text="", icon="FILE_IMAGE")
    row = layout.row(align=True)
    for k in tree.kernels:
        state, _ = runtime.kernel_status(tree, k.name)
        sub = row.row(align=True)
        sub.alert = state == "dead"
        sub.label(text=k.name, icon=STATE_ICONS.get(state, "DOT"))


class PN_UL_kernels(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        from ..kernels import runtime

        state, _ = runtime.kernel_status(data, item.name)
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False, icon=STATE_ICONS.get(state, "DOT"))
        row.label(text=item.kind.title() if item.kind != "SSH" else f"ssh {item.host}")
        if data.default_kernel == item.name:
            row.label(text="", icon="SOLO_ON")


class PN_PT_kernels(bpy.types.Panel):
    bl_space_type = "NODE_EDITOR"
    bl_region_type = "UI"
    bl_category = "Canvas"
    bl_label = "Kernels"

    @classmethod
    def poll(cls, context):
        return canvas_poll(context)

    def draw(self, context):
        from ..kernels import environment, runtime

        tree = context.space_data.edit_tree
        lay = self.layout
        row = lay.row()
        row.template_list("PN_UL_kernels", "", tree, "kernels", tree, "kernel_index", rows=3)
        col = row.column(align=True)
        col.operator_menu_enum("pynodes.kernel_add", "kind", text="", icon="ADD")
        col.operator("pynodes.kernel_remove", text="", icon="REMOVE")
        lay.prop_search(tree, "default_kernel", tree, "kernels", text="Default")
        i = tree.kernel_index
        if not (0 <= i < len(tree.kernels)):
            return
        k = tree.kernels[i]
        box = lay.box()
        box.prop(k, "kind")
        if k.kind == "PYTHON":
            box.prop(k, "python")
            if not k.python:
                from .. import prefs

                found = environment.default_python(prefs.get().python)
                box.label(text=f"auto: {found or 'none found'}", icon="INFO")
        elif k.kind == "KERNELSPEC":
            box.prop(k, "spec")
        elif k.kind == "SSH":
            box.prop(k, "host")
            box.prop(k, "remote_python")
            box.prop(k, "remote_cwd")
        elif k.kind == "CONNECTION":
            box.prop(k, "connection_file")
        if k.kind != "SSH" and k.kind != "CONNECTION":
            box.prop(k, "cwd")
        state, err = runtime.kernel_status(tree, k.name)
        row = box.row(align=True)
        row.label(text=f"Status: {state}", icon=STATE_ICONS.get(state, "DOT"))
        op = row.operator("pynodes.interrupt", text="", icon="PAUSE")
        op.kernel = k.name
        op = row.operator("pynodes.restart_kernel", text="", icon="FILE_REFRESH")
        op.kernel = k.name
        op = row.operator("pynodes.restart_kernel", text="", icon="QUIT")
        op.kernel = k.name
        op.stop = True
        if err:
            col = box.column(align=True)
            col.alert = True
            for line in err.strip().split("\n")[-8:]:
                col.label(text=line[:120])
        col = lay.column(align=True)
        col.operator("pynodes.create_env", icon="PACKAGE")
        if ENV_STATUS["running"] or ENV_STATUS["log"]:
            for line in ENV_STATUS["log"].split("\n")[-4:]:
                col.label(text=line[:100])


class PN_PT_cell(bpy.types.Panel):
    bl_space_type = "NODE_EDITOR"
    bl_region_type = "UI"
    bl_category = "Canvas"
    bl_label = "Cell"

    @classmethod
    def poll(cls, context):
        if not canvas_poll(context):
            return False
        n = context.space_data.edit_tree.nodes.active
        return n is not None and n.bl_idname == "PNCellNode"

    def draw(self, context):
        n = context.space_data.edit_tree.nodes.active
        lay = self.layout
        lay.prop(n, "cell_type", expand=True)
        if n.cell_type == "CODE":
            row = lay.row()
            row.label(text="Kernel")
            row.context_pointer_set("pn_cell", n)
            row.menu("PN_MT_cell_kernel", text=n.resolved_kernel(), icon="NODE_COMPOSITING")
            lay.prop(n, "out_name")
            col = lay.column(align=True)
            col.label(text="Inputs (variable names)")
            for s in n.inputs:
                if s.bl_idname != "PNSocket":
                    continue
                row = col.row(align=True)
                row.prop(s, "name", text="")
                src = s.links[0].from_node.label or s.links[0].from_node.name if s.is_linked else "unlinked"
                row.label(text=f"<- {src}")
                row.operator("pynodes.remove_input", text="", icon="X").name = s.name
            if not any(s.bl_idname == "PNSocket" for s in n.inputs):
                col.label(text="Drag a link onto '+ input' to add one", icon="INFO")
        lay.prop(n, "max_lines")
        row = lay.row(align=True)
        row.prop(n, "show_code", toggle=True)
        row.prop(n, "show_output", toggle=True)
        lay.operator("pynodes.format_cell", icon="ALIGN_LEFT")


class PN_PT_canvas(bpy.types.Panel):
    bl_space_type = "NODE_EDITOR"
    bl_region_type = "UI"
    bl_category = "Canvas"
    bl_label = "Canvas"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return canvas_poll(context)

    def draw(self, context):
        lay = self.layout
        col = lay.column(align=True)
        col.operator("pynodes.run_all", icon="PLAY")
        col.operator("pynodes.run_all", text="Run Stale Cells", icon="FILE_REFRESH").stale_only = True
        col.operator("pynodes.clear_outputs", text="Clear All Outputs", icon="X").all = True
        col = lay.column(align=True)
        col.operator("pynodes.import_files", text="Add Files...", icon="FILE_IMAGE")
        col.operator("pynodes.export_notebook", icon="EXPORT")
        lay.label(text="Double-click a cell to edit. Shift+Enter runs.", icon="INFO")


def draw_add_menu(self, context):
    if not canvas_poll(context):
        return
    lay = self.layout
    lay.separator()
    lay.operator("pynodes.add_cell", text="Code Cell", icon="CONSOLE").cell_type = "CODE"
    op = lay.operator("pynodes.add_cell", text="Blender Cell", icon="BLENDER")
    op.cell_type = "CODE"
    op.kernel = "blender"
    lay.operator("pynodes.add_cell", text="Markdown Cell", icon="TEXT").cell_type = "MARKDOWN"
    lay.operator("pynodes.import_files", text="Files (images, video, notebooks, data)...", icon="FILE_IMAGE")
    op = lay.operator("node.add_node", text="Frame", icon="NODE")
    op.type = "NodeFrame"
    op.use_transform = True
    lay.separator()
    lay.operator("pynodes.example_canvas", text="Example Canvas", icon="FILE_BLEND")


def draw_workspace_menu(self, context):
    lay = self.layout
    lay.separator()
    lay.operator("pynodes.add_workspace", text="Add Research Canvas Workspace", icon="NODETREE")


_keymaps = []


def register_keymaps():
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc is None:
        return
    km = kc.keymaps.new(name="Node Editor", space_type="NODE_EDITOR")
    for args, op, props in (
        (("LEFTMOUSE", "DOUBLE_CLICK"), "pynodes.canvas_click", {}),
        (("RET", "PRESS"), "pynodes.edit_active", {}),
        (("RET", "PRESS", False, True), "pynodes.run_selected", {}),  # shift
        (("RET", "PRESS", True), "pynodes.run_selected", {}),  # ctrl
        (("RET", "PRESS", False, False, False, True), "pynodes.run_selected", {}),  # cmd
        (("A", "PRESS", False, True, True), "pynodes.add_cell", {"cell_type": "CODE"}),  # shift+alt+A
    ):
        ev, val = args[0], args[1]
        ctrl = len(args) > 2 and args[2]
        shift = len(args) > 3 and args[3]
        alt = len(args) > 4 and args[4]
        oskey = len(args) > 5 and args[5]
        kmi = km.keymap_items.new(op, ev, val, ctrl=ctrl, shift=shift, alt=alt, oskey=oskey)
        for k, v in props.items():
            setattr(kmi.properties, k, v)
        _keymaps.append((km, kmi))


def unregister_keymaps():
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _keymaps.clear()


classes = (PN_UL_kernels, PN_PT_kernels, PN_PT_cell, PN_PT_canvas)


def register():
    bpy.types.NODE_HT_header.append(draw_header)
    bpy.types.NODE_MT_add.append(draw_add_menu)
    bpy.types.TOPBAR_MT_workspace_menu.append(draw_workspace_menu)
    register_keymaps()


def unregister():
    unregister_keymaps()
    bpy.types.NODE_MT_add.remove(draw_add_menu)
    bpy.types.TOPBAR_MT_workspace_menu.remove(draw_workspace_menu)
    bpy.types.NODE_HT_header.remove(draw_header)
