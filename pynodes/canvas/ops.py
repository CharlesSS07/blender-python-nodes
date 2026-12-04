"""Operators: running, kernels, adding things to the canvas, import/export."""

import base64
import json
import os
import subprocess
import threading

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, StringProperty

from . import layout
from .nodes import KERNEL_KINDS, TREE_ID, code_hash


def canvas_poll(context):
    sp = context.space_data
    return sp is not None and sp.type == "NODE_EDITOR" and getattr(sp, "tree_type", "") == TREE_ID and \
        sp.edit_tree is not None


class CanvasOp:
    @classmethod
    def poll(cls, context):
        return canvas_poll(context)


def _cell(tree, uid):
    for n in tree.nodes:
        if n.bl_idname == "PNCellNode" and n.uid == uid:
            return n
    return None


def _report_kernel_error(op, e):
    op.report({"ERROR"}, str(e))
    return {"CANCELLED"}


# ---------------------------------------------------------------------------- canvas

class PN_OT_new_canvas(bpy.types.Operator):
    """Create a new research canvas and show it in this editor"""
    bl_idname = "pynodes.new_canvas"
    bl_label = "New Canvas"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(default="Canvas")

    def execute(self, context):
        from . import examples

        tree = bpy.data.node_groups.new(self.name, TREE_ID)
        tree.ensure_kernels()
        tree.use_fake_user = True
        examples.add_welcome(tree)
        _show_tree(context, tree)
        return {"FINISHED"}


def _show_tree(context, tree, area=None):
    """Show tree in the given (or current) node editor and frame it once it has been laid out."""
    area = area or context.area
    if area is None or area.type != "NODE_EDITOR":
        return
    sp = area.spaces.active
    sp.tree_type = TREE_ID
    sp.node_tree = tree
    win = context.window

    def frame():
        try:
            region = next(r for r in area.regions if r.type == "WINDOW")
            with bpy.context.temp_override(window=win, area=area, region=region):
                bpy.ops.node.view_all()
        except Exception:
            pass
        return None

    bpy.app.timers.register(frame, first_interval=0.4)


class PN_OT_example_canvas(bpy.types.Operator):
    """Create a filled-in example canvas (python and Blender kernels, a render, data, a reference board) and run it"""
    bl_idname = "pynodes.example_canvas"
    bl_label = "Example Canvas"
    bl_options = {"REGISTER", "UNDO"}

    run: BoolProperty(name="Run All", default=True)

    def execute(self, context):
        from . import examples
        from ..kernels import runtime

        tree = bpy.data.node_groups.new("Example", TREE_ID)
        examples.build_example(tree)
        tree.use_fake_user = True
        _show_tree(context, tree)
        if self.run:
            cells = [n for n in tree.nodes if n.bl_idname == "PNCellNode" and n.cell_type == "CODE"]
            try:
                runtime.run_cells(tree, [n.uid for n in runtime.reading_order(tree, cells)])
            except runtime.KernelFailed as e:
                return _report_kernel_error(self, e)
        return {"FINISHED"}


WORKSPACE_NAME = "Research"


class PN_OT_add_workspace(bpy.types.Operator):
    """Add a Research workspace: a full-window research canvas with its sidebar"""
    bl_idname = "pynodes.add_workspace"
    bl_label = "Research Canvas"
    bl_options = {"REGISTER"}

    def execute(self, context):
        ws = bpy.data.workspaces.get(WORKSPACE_NAME)
        if ws is not None:
            context.window.workspace = ws
        else:
            path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data",
                                "workspace.blend")
            if not os.path.exists(path):
                self.report({"ERROR"}, f"workspace template missing: {path}")
                return {"CANCELLED"}
            bpy.ops.workspace.append_activate(idname=WORKSPACE_NAME, filepath=path)
        win = context.window
        bpy.app.timers.register(lambda: _setup_workspace(win), first_interval=0.1)
        return {"FINISHED"}


def _setup_workspace(win):
    """Give the workspace's canvas editor a canvas (an existing one, else a new one with the welcome note)."""
    from . import examples

    try:
        screen = win.screen
    except ReferenceError:
        return None
    area = next((a for a in screen.areas if a.type == "NODE_EDITOR"), None)
    if area is None:
        return None
    sp = area.spaces.active
    if sp.tree_type != TREE_ID or sp.node_tree is None:
        tree = next((t for t in bpy.data.node_groups if t.bl_idname == TREE_ID), None)
        if tree is None:
            tree = bpy.data.node_groups.new("Canvas", TREE_ID)
            tree.ensure_kernels()
            examples.add_welcome(tree)
        with bpy.context.temp_override(window=win, area=area):
            _show_tree(bpy.context, tree, area)
    return None


# ---------------------------------------------------------------------------- run

class PN_OT_run_cell(CanvasOp, bpy.types.Operator):
    """Run this cell (and any stale cells it depends on)"""
    bl_idname = "pynodes.run_cell"
    bl_label = "Run Cell"

    uid: StringProperty()

    def execute(self, context):
        from ..kernels import runtime

        tree = context.space_data.edit_tree
        try:
            runtime.run_cells(tree, [self.uid])
        except runtime.KernelFailed as e:
            return _report_kernel_error(self, e)
        return {"FINISHED"}


class PN_OT_run_selected(CanvasOp, bpy.types.Operator):
    """Run the selected cells in canvas reading order"""
    bl_idname = "pynodes.run_selected"
    bl_label = "Run Selected Cells"

    def execute(self, context):
        from ..kernels import runtime

        tree = context.space_data.edit_tree
        cells = [n for n in tree.nodes if n.bl_idname == "PNCellNode" and n.select and n.cell_type == "CODE"]
        if not cells:
            return {"PASS_THROUGH"}
        try:
            runtime.run_cells(tree, [n.uid for n in runtime.reading_order(tree, cells)])
        except runtime.KernelFailed as e:
            return _report_kernel_error(self, e)
        return {"FINISHED"}


class PN_OT_run_all(CanvasOp, bpy.types.Operator):
    """Run every code cell: dependencies first, otherwise top-to-bottom, left-to-right"""
    bl_idname = "pynodes.run_all"
    bl_label = "Run All"

    stale_only: BoolProperty(name="Only Stale", default=False)

    def execute(self, context):
        from ..kernels import runtime

        tree = context.space_data.edit_tree
        cells = [n for n in tree.nodes if n.bl_idname == "PNCellNode" and n.cell_type == "CODE"]
        if self.stale_only:
            cells = [n for n in cells if n.is_stale(runtime.session_of(tree, n.resolved_kernel()))]
        try:
            runtime.run_cells(tree, [n.uid for n in runtime.reading_order(tree, cells)])
        except runtime.KernelFailed as e:
            return _report_kernel_error(self, e)
        return {"FINISHED"}


class PN_OT_interrupt(CanvasOp, bpy.types.Operator):
    """Interrupt a kernel (all kernels if none given)"""
    bl_idname = "pynodes.interrupt"
    bl_label = "Interrupt"

    kernel: StringProperty()

    def execute(self, context):
        from ..kernels import runtime

        tree = context.space_data.edit_tree
        names = [self.kernel] if self.kernel else [k.name for k in tree.kernels]
        for name in names:
            runtime.interrupt_kernel(tree, name)
        return {"FINISHED"}


class PN_OT_restart_kernel(CanvasOp, bpy.types.Operator):
    """Restart a kernel. Its variables are lost and every cell on it becomes stale"""
    bl_idname = "pynodes.restart_kernel"
    bl_label = "Restart Kernel"

    kernel: StringProperty()
    stop: BoolProperty(default=False)

    @classmethod
    def description(cls, context, props):
        if props.kernel:
            return f"{'Stop' if props.stop else 'Restart'} the {props.kernel} kernel. Its variables are lost"
        return "Restart every kernel of this canvas. Variables are lost and every cell becomes stale"

    def execute(self, context):
        from ..kernels import runtime

        tree = context.space_data.edit_tree
        names = [self.kernel] if self.kernel else [k.name for k in tree.kernels]
        for name in names:
            if self.stop:
                runtime.shutdown_kernel(tree, name)
            else:
                try:
                    runtime.restart_kernel(tree, name)
                except runtime.KernelFailed as e:
                    return _report_kernel_error(self, e)
        runtime.tag_all()
        return {"FINISHED"}


class PN_OT_set_cell_kernel(CanvasOp, bpy.types.Operator):
    """Run this cell on this kernel"""
    bl_idname = "pynodes.set_cell_kernel"
    bl_label = "Set Kernel"
    bl_options = {"REGISTER", "UNDO"}

    uid: StringProperty()
    kernel: StringProperty()

    def execute(self, context):
        n = _cell(context.space_data.edit_tree, self.uid)
        if n is None:
            return {"CANCELLED"}
        n.kernel = self.kernel
        return {"FINISHED"}


class PN_MT_cell_kernel(bpy.types.Menu):
    """Choose the kernel this cell runs on"""
    bl_idname = "PN_MT_cell_kernel"
    bl_label = "Kernel"

    def draw(self, context):
        cell = getattr(context, "pn_cell", None)
        if cell is None:
            return
        tree = cell.id_data
        lay = self.layout
        for k in tree.kernels:
            op = lay.operator("pynodes.set_cell_kernel", text=k.name,
                              icon="RADIOBUT_ON" if cell.resolved_kernel() == k.name else "RADIOBUT_OFF")
            op.uid, op.kernel = cell.uid, k.name
        lay.separator()
        lay.label(text="Add or edit kernels in the sidebar (N)", icon="INFO")


class PN_OT_clear_outputs(CanvasOp, bpy.types.Operator):
    """Clear outputs (of one cell, or of the selected cells)"""
    bl_idname = "pynodes.clear_outputs"
    bl_label = "Clear Outputs"
    bl_options = {"REGISTER", "UNDO"}

    uid: StringProperty()
    all: BoolProperty(default=False)

    def execute(self, context):
        from ..render import outputs

        tree = context.space_data.edit_tree
        for n in tree.nodes:
            if n.bl_idname != "PNCellNode":
                continue
            if self.all or (self.uid and n.uid == self.uid) or (not self.uid and n.select):
                outputs.clear_outputs(n)
                n.execution_count = 0
                if n.state != "RUNNING":
                    n.state = "IDLE"
        return {"FINISHED"}


# ---------------------------------------------------------------------------- adding

def _cursor(context):
    sp = context.space_data
    loc = sp.cursor_location
    return float(loc[0]), float(loc[1])


def _kernel_neighbour(context, tree, loc):
    """The selected code cell, else the nearest code cell just above loc (overlapping it horizontally)."""
    cells = [n for n in tree.nodes if n.bl_idname == "PNCellNode" and n.cell_type == "CODE"]
    act = tree.nodes.active
    if act in cells and act.select:
        return act
    S = layout.ui_scale(context)
    best, best_d = None, 1200.0
    for n in cells:
        x, y = n.location_absolute
        w, h = n.dimensions[0] / S, n.dimensions[1] / S
        d = loc[1] - (y - h) if loc[1] <= y - h + 50 else None
        if d is None or not (x - 200 <= loc[0] <= x + w):
            continue
        d = abs(d)
        if d < best_d:
            best, best_d = n, d
    return best


def _view_center(context):
    """Node-space point a little left of and above the middle of the canvas region."""
    area = context.area
    region = next((r for r in area.regions if r.type == "WINDOW"), None) if area else None
    if region is None:
        return _cursor(context)
    S = layout.ui_scale(context)
    vx, vy = region.view2d.region_to_view(region.width * 0.5, region.height * 0.6)
    return vx / S - 300, vy / S


def _deselect(tree):
    for n in tree.nodes:
        n.select = False


def make_cell(tree, code="", cell_type="CODE", location=(0, 0), kernel="", width=None):
    n = tree.nodes.new("PNCellNode")
    n.code = code
    n.cell_type = cell_type
    n.kernel = kernel
    n.location = location
    if width:
        n.width = width
    return n


class PN_OT_add_cell(CanvasOp, bpy.types.Operator):
    """Add a code or markdown cell at the mouse"""
    bl_idname = "pynodes.add_cell"
    bl_label = "Add Cell"
    bl_options = {"REGISTER", "UNDO"}

    cell_type: EnumProperty(items=[("CODE", "Code", ""), ("MARKDOWN", "Markdown", "")], default="CODE")
    kernel: StringProperty()
    code: StringProperty(options={"SKIP_SAVE"})

    def invoke(self, context, event):
        from . import draw  # noqa: F401

        from_menu = event.type in ("LEFTMOUSE", "RET", "NUMPAD_ENTER", "SPACE")
        if context.region is not None and context.region.type == "WINDOW" and not from_menu:
            xf = layout.ViewXf(context)
            self._loc = xf.inv(event.mouse_region_x, event.mouse_region_y)
        else:  # from a menu or header button: the mouse is over the menu, so use the middle of the view
            self._loc = _view_center(context)
        return self.execute(context)

    def execute(self, context):
        tree = context.space_data.edit_tree
        tree.ensure_kernels()
        loc = getattr(self, "_loc", None) or _cursor(context)
        kernel = self.kernel
        if not kernel and self.cell_type == "CODE":
            src = _kernel_neighbour(context, tree, loc)
            if src is not None:
                kernel = src.kernel  # runs of cells usually share a kernel: continue the one above
        _deselect(tree)
        n = make_cell(tree, self.code, self.cell_type, (loc[0], loc[1]), kernel)
        n.select = True
        tree.nodes.active = n
        bpy.ops.pynodes.edit_cell("INVOKE_DEFAULT", uid=n.uid)
        return {"FINISHED"}


class PN_OT_add_cell_below(CanvasOp, bpy.types.Operator):
    """Add a cell below another one and edit it"""
    bl_idname = "pynodes.add_cell_below"
    bl_label = "Add Cell Below"
    bl_options = {"REGISTER", "UNDO"}

    uid: StringProperty()

    def invoke(self, context, event):
        tree = context.space_data.edit_tree
        src = _cell(tree, self.uid) or tree.nodes.active
        if src is None:
            return {"CANCELLED"}
        S = layout.ui_scale(context)
        x, y = src.location_absolute
        h = src.dimensions[1] / S
        _deselect(tree)
        n = make_cell(tree, "", "CODE", (x, y - h - 30), src.kernel, src.width)
        if src.parent:
            n.parent = src.parent
            n.location_absolute = (x, y - h - 30)
        n.select = True
        tree.nodes.active = n
        bpy.ops.pynodes.edit_cell("INVOKE_DEFAULT", uid=n.uid)
        return {"FINISHED"}


class PN_OT_canvas_click(CanvasOp, bpy.types.Operator):
    """Double-click: edit a cell's code, play/pause a video, or open an image in the Image Editor"""
    bl_idname = "pynodes.canvas_click"
    bl_label = "Canvas Double Click"

    def invoke(self, context, event):
        from . import draw

        node, kind, payload = draw.hit_test(context, event.mouse_region_x, event.mouse_region_y)
        if node is None:
            return {"PASS_THROUGH"}
        if node.bl_idname == "PNCellNode":
            if kind == "CODE":
                return bpy.ops.pynodes.edit_cell("INVOKE_DEFAULT", uid=node.uid, place_cursor=True)
            if kind == "OUT":
                r = node.results[payload]
                if r.kind == "VIDEO":
                    from ..render import video

                    p = video.player(r.path)
                    p.pause() if p.playing else p.play()
                    return {"FINISHED"}
                if r.kind == "HTML":
                    return _open_html(r.html)
                if r.kind == "IMAGE" and r.image is not None:
                    return _open_image(context, r.image)
            return {"PASS_THROUGH"}
        if node.bl_idname == "PNVideoNode":
            node.playing = not node.playing
            return {"FINISHED"}
        if node.bl_idname == "PNImageNode" and node.image is not None:
            return _open_image(context, node.image)
        return {"PASS_THROUGH"}


def _open_html(html):
    """Open an HTML output (plotly, bokeh, rich reprs) in the system browser, fully interactive."""
    import uuid
    import webbrowser

    from ..render import cache, html as html_render

    path = cache.path_for(f"view-{uuid.uuid4().hex[:8]}.html")
    with open(path, "w", encoding="utf8") as f:
        f.write(html_render.standalone(html))
    webbrowser.open("file://" + path)
    return {"FINISHED"}


def _open_image(context, img):
    """Show an image full size in a new Image Editor window."""
    try:
        bpy.ops.wm.window_new()
        win = context.window_manager.windows[-1]
        area = win.screen.areas[0]
        area.type = "IMAGE_EDITOR"
        area.spaces[0].image = img
    except Exception:
        return {"CANCELLED"}
    return {"FINISHED"}


class PN_OT_edit_active(CanvasOp, bpy.types.Operator):
    """Edit the active cell"""
    bl_idname = "pynodes.edit_active"
    bl_label = "Edit Active Cell"

    def invoke(self, context, event):
        n = context.space_data.edit_tree.nodes.active
        if n is None or n.bl_idname != "PNCellNode" or not n.select:
            return {"PASS_THROUGH"}
        return bpy.ops.pynodes.edit_cell("INVOKE_DEFAULT", uid=n.uid)


class PN_OT_add_image(CanvasOp, bpy.types.Operator):
    """Add images to the canvas"""
    bl_idname = "pynodes.add_media"
    bl_label = "Add Images / Video"
    bl_options = {"REGISTER", "UNDO"}

    directory: StringProperty(subtype="DIR_PATH", options={"SKIP_SAVE", "HIDDEN"})
    files: CollectionProperty(type=bpy.types.OperatorFileListElement, options={"SKIP_SAVE", "HIDDEN"})
    filter_image: BoolProperty(default=True, options={"HIDDEN"})
    filter_movie: BoolProperty(default=True, options={"HIDDEN"})
    filter_folder: BoolProperty(default=True, options={"HIDDEN"})

    def invoke(self, context, event):
        xf = layout.ViewXf(context)
        self._loc = xf.inv(event.mouse_region_x, event.mouse_region_y)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        paths = [os.path.join(self.directory, f.name) for f in self.files if f.name]
        loc = getattr(self, "_loc", None) or _cursor(context)
        import_paths(context, context.space_data.edit_tree, paths, loc)
        return {"FINISHED"}


# ---------------------------------------------------------------------------- import / drop

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".exr", ".hdr", ".tga", ".dds", ".psd",
             ".jp2", ".cin", ".dpx", ".sgi", ".rgb"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".gif", ".ogv", ".mpg", ".mpeg", ".flv"}
MESH_EXT = {".obj": "bpy.ops.wm.obj_import(filepath={p!r})",
            ".ply": "bpy.ops.wm.ply_import(filepath={p!r})",
            ".stl": "bpy.ops.wm.stl_import(filepath={p!r})",
            ".glb": "bpy.ops.import_scene.gltf(filepath={p!r})",
            ".gltf": "bpy.ops.import_scene.gltf(filepath={p!r})",
            ".fbx": "bpy.ops.import_scene.fbx(filepath={p!r})",
            ".usd": "bpy.ops.wm.usd_import(filepath={p!r})",
            ".usdz": "bpy.ops.wm.usd_import(filepath={p!r})",
            ".abc": "bpy.ops.wm.alembic_import(filepath={p!r})"}
DATA_LOADERS = {
    ".csv": "import pandas as pd\n{v} = pd.read_csv({p!r})\n{v}",
    ".tsv": "import pandas as pd\n{v} = pd.read_csv({p!r}, sep='\\t')\n{v}",
    ".parquet": "import pandas as pd\n{v} = pd.read_parquet({p!r})\n{v}",
    ".xlsx": "import pandas as pd\n{v} = pd.read_excel({p!r})\n{v}",
    ".json": "import json\nwith open({p!r}) as f:\n    {v} = json.load(f)\n{v}",
    ".jsonl": "import pandas as pd\n{v} = pd.read_json({p!r}, lines=True)\n{v}",
    ".npy": "import numpy as np\n{v} = np.load({p!r})\n{v}.shape, {v}.dtype",
    ".npz": "import numpy as np\n{v} = dict(np.load({p!r}))\n{{k: x.shape for k, x in {v}.items()}}",
    ".h5": "import h5py\n{v} = h5py.File({p!r}, 'r')\nlist({v}.keys())",
    ".hdf5": "import h5py\n{v} = h5py.File({p!r}, 'r')\nlist({v}.keys())",
    ".pt": "import torch\n{v} = torch.load({p!r}, map_location='cpu')\ntype({v})",
    ".pkl": "import pickle\nwith open({p!r}, 'rb') as f:\n    {v} = pickle.load(f)\ntype({v})",
    ".txt": "with open({p!r}) as f:\n    {v} = f.read()\nprint({v}[:2000])",
    ".log": "!tail -n 50 {q}",
    ".wav": "from IPython.display import Audio\nAudio({p!r})",
}
TEXT_CELL_EXT = {".py": "CODE", ".md": "MARKDOWN"}
ALL_EXT = sorted(IMAGE_EXT | VIDEO_EXT | set(MESH_EXT) | set(DATA_LOADERS) | set(TEXT_CELL_EXT) | {".ipynb"})


def import_paths(context, tree, paths, loc):
    """Add files to the canvas at loc (node units): images/video as media nodes (packed in a grid),
    notebooks as cell columns, code/markdown as cells, data and 3D files as loader cells."""
    tree.ensure_kernels()
    x0, y0 = loc
    _deselect(tree)
    media = [p for p in paths if os.path.splitext(p)[1].lower() in IMAGE_EXT | VIDEO_EXT]
    others = [p for p in paths if p not in media]
    created = []
    # PureRef-like row packing: equal row height, wrap at a max row width
    row_h, max_w, gap = 300.0, 1900.0, 24.0
    x, y = x0, y0
    for p in sorted(media):
        ext = os.path.splitext(p)[1].lower()
        if ext in IMAGE_EXT:
            try:
                img = bpy.data.images.load(p, check_existing=True)
            except RuntimeError:
                continue
            if img.packed_file is None:
                try:
                    img.pack()  # a board travels with its .blend, like a PureRef file
                except RuntimeError:
                    pass
            n = tree.nodes.new("PNImageNode")
            n.image = img
            from ..render import exr

            iw, ih = exr.image_size(img)
            aspect = iw / ih if iw and ih else 1.0
        else:
            n = tree.nodes.new("PNVideoNode")
            n.filepath = p
            from ..render import video

            video.info_for(p)
            aspect = 16 / 9
        w = max(120.0, min(1200.0, row_h * aspect))
        n.width = w + 2 * layout.PAD_X
        if x > x0 and x + n.width > x0 + max_w:
            x = x0
            y -= row_h + layout.TOP_IMAGE + gap + 30
        n.location = (x, y)
        x += n.width + gap
        created.append(n)
    if media:
        y -= row_h + layout.TOP_IMAGE + gap + 60
        x = x0
    for p in others:
        ext = os.path.splitext(p)[1].lower()
        name = os.path.basename(p)
        var = layout.sanitize_identifier(os.path.splitext(name)[0]).lower()
        if ext == ".ipynb":
            nodes = import_notebook(tree, p, (x, y))
            created += nodes
            x += 720
            continue
        if ext in TEXT_CELL_EXT:
            with open(p, encoding="utf8", errors="replace") as f:
                text = f.read()
            n = make_cell(tree, text, TEXT_CELL_EXT[ext], (x, y))
        elif ext in MESH_EXT:
            code = f"# import {name}\n" + MESH_EXT[ext].format(p=p) + "\n[o.name for o in C.selected_objects]"
            n = make_cell(tree, code, "CODE", (x, y), kernel=_blender_kernel_name(tree))
        else:
            import shlex

            tmpl = DATA_LOADERS.get(ext, "{v}_path = {p!r}\n{v}_path")
            n = make_cell(tree, f"# {name}\n" + tmpl.format(p=p, v=var, q=shlex.quote(p)), "CODE", (x, y))
        created.append(n)
        y -= layout.cell_content_height(n) + layout.TOP_CELL + 60
    for n in created:
        n.select = True
    if created:
        tree.nodes.active = created[-1]
    return created


def _blender_kernel_name(tree):
    for k in tree.kernels:
        if k.kind == "BLENDER":
            return k.name
    k = tree.kernels.add()
    k.name = "blender"
    k.kind = "BLENDER"
    return k.name


class PN_OT_import_files(bpy.types.Operator):
    """Drop images, video, notebooks, code, data or 3D files onto the canvas"""
    bl_idname = "pynodes.import_files"
    bl_label = "Add Files to Canvas"
    bl_options = {"REGISTER", "UNDO"}

    directory: StringProperty(subtype="DIR_PATH", options={"SKIP_SAVE", "HIDDEN"})
    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE", "HIDDEN"})
    files: CollectionProperty(type=bpy.types.OperatorFileListElement, options={"SKIP_SAVE", "HIDDEN"})

    @classmethod
    def poll(cls, context):
        return canvas_poll(context)

    def invoke(self, context, event):
        xf = layout.ViewXf(context) if context.region and context.region.type == "WINDOW" else None
        self._loc = xf.inv(event.mouse_region_x, event.mouse_region_y) if xf else _cursor(context)
        if not self.files and not self.filepath:
            context.window_manager.fileselect_add(self)
            return {"RUNNING_MODAL"}
        return self.execute(context)

    def execute(self, context):
        if self.files and self.directory:
            paths = [os.path.join(self.directory, f.name) for f in self.files if f.name]
        else:
            paths = [self.filepath] if self.filepath else []
        expanded = []
        for p in paths:
            if os.path.isdir(p):
                for root, _, names in os.walk(p):
                    for nm in sorted(names):
                        if os.path.splitext(nm)[1].lower() in IMAGE_EXT | VIDEO_EXT:
                            expanded.append(os.path.join(root, nm))
            else:
                expanded.append(p)
        loc = getattr(self, "_loc", None) or _cursor(context)
        made = import_paths(context, context.space_data.edit_tree, expanded, loc)
        self.report({"INFO"}, f"Added {len(made)} item(s)")
        return {"FINISHED"}


class PN_FH_canvas(bpy.types.FileHandler):
    bl_idname = "PN_FH_canvas"
    bl_label = "Research Canvas"
    bl_import_operator = "pynodes.import_files"
    bl_file_extensions = ";".join(ALL_EXT)

    @classmethod
    def poll_drop(cls, context):
        return canvas_poll(context)


# ---------------------------------------------------------------------------- notebooks

def import_notebook(tree, path, loc):
    from ..render import outputs

    with open(path, encoding="utf8") as f:
        nb = json.load(f)
    frame = tree.nodes.new("NodeFrame")
    frame.label = os.path.basename(path)
    frame.label_size = 28
    frame.shrink = True
    x, y = loc
    nodes = []
    lang = ((nb.get("metadata") or {}).get("kernelspec") or {}).get("language", "python")
    for c in nb.get("cells", []):
        src = c.get("source", "")
        src = "".join(src) if isinstance(src, list) else src
        ctype = c.get("cell_type")
        if ctype not in ("code", "markdown"):
            continue
        n = make_cell(tree, src, "CODE" if ctype == "code" else "MARKDOWN", (x, y), width=680)
        n.parent = frame
        n.location_absolute = (x, y)
        if ctype == "code":
            n.execution_count = c.get("execution_count") or 0
            for o in c.get("outputs", []):
                ot = o.get("output_type")
                if ot == "stream":
                    t = o.get("text", "")
                    outputs.append_stream(n, o.get("name", "stdout"), "".join(t) if isinstance(t, list) else t)
                elif ot in ("display_data", "execute_result"):
                    data = {k: ("".join(v) if isinstance(v, list) and not k.startswith("image/") else v)
                            for k, v in (o.get("data") or {}).items()}
                    for k in ("image/png", "image/jpeg"):
                        if isinstance(data.get(k), list):
                            data[k] = "".join(data[k])
                    outputs.add_bundle(n, data, o.get("metadata") or {})
                elif ot == "error":
                    outputs.handle_iopub(n, "error", o, {})
            if n.execution_count:
                n.state = "DONE"
        nodes.append(n)
        y -= layout.cell_content_height(n) + layout.TOP_CELL + 50
    if lang != "python":
        print(f"pynodes: notebook language is {lang}; add a kernelspec kernel to run it")
    return nodes


def _image_png_b64(img):
    if img.packed_file is not None:
        data = img.packed_file.data
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return "image/png", base64.b64encode(data).decode()
        if data[:3] == b"\xff\xd8\xff":
            return "image/jpeg", base64.b64encode(data).decode()
    from ..render import cache

    tmp = cache.path_for("export.png")
    copy = img.copy()
    copy.filepath_raw = tmp
    copy.file_format = "PNG"
    copy.save()
    bpy.data.images.remove(copy)
    with open(tmp, "rb") as f:
        return "image/png", base64.b64encode(f.read()).decode()


def export_notebook(tree, path):
    from ..kernels import runtime

    cells_out = []
    cells = runtime.reading_order(tree, [n for n in tree.nodes if n.bl_idname == "PNCellNode"])
    for n in cells:
        src = n.code.split("\n")
        source = [ln + "\n" for ln in src[:-1]] + [src[-1]]
        if n.cell_type == "MARKDOWN":
            cells_out.append({"cell_type": "markdown", "metadata": {}, "source": source})
            continue
        outs = []
        for r in n.results:
            if r.kind == "STREAM":
                outs.append({"output_type": "stream", "name": r.stream or "stdout", "text": r.text})
            elif r.kind == "TEXT":
                outs.append({"output_type": "display_data", "metadata": {}, "data": {"text/plain": r.text}})
            elif r.kind == "ERROR":
                outs.append({"output_type": "error", "ename": "Error", "evalue": "",
                             "traceback": r.text.split("\n")})
            elif r.kind == "IMAGE" and r.image is not None:
                mime, b64 = _image_png_b64(r.image)
                outs.append({"output_type": "display_data", "metadata": {}, "data": {mime: b64}})
            elif r.kind == "HTML":
                outs.append({"output_type": "display_data", "metadata": {},
                             "data": {"text/html": r.html, "text/plain": r.text}})
            elif r.kind == "MARKDOWN":
                outs.append({"output_type": "display_data", "metadata": {}, "data": {"text/markdown": r.text}})
            elif r.kind == "VIDEO":
                outs.append({"output_type": "display_data", "metadata": {}, "data": {"text/plain": r.path}})
        cells_out.append({"cell_type": "code", "execution_count": n.execution_count or None, "metadata": {
            "pynodes": {"kernel": n.resolved_kernel(), "location": list(n.location_absolute)}},
                          "source": source, "outputs": outs})
    nb = {"nbformat": 4, "nbformat_minor": 5, "cells": cells_out,
          "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}}}
    with open(path, "w", encoding="utf8") as f:
        json.dump(nb, f, indent=1)


class PN_OT_export_notebook(CanvasOp, bpy.types.Operator):
    """Export the canvas cells (reading order) and their outputs as a Jupyter notebook"""
    bl_idname = "pynodes.export_notebook"
    bl_label = "Export Notebook"

    filepath: StringProperty(subtype="FILE_PATH")
    filter_glob: StringProperty(default="*.ipynb", options={"HIDDEN"})

    def invoke(self, context, event):
        tree = context.space_data.edit_tree
        base = os.path.dirname(bpy.data.filepath) if bpy.data.filepath else os.path.expanduser("~")
        self.filepath = os.path.join(base, f"{bpy.path.clean_name(tree.name)}.ipynb")
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        export_notebook(context.space_data.edit_tree, bpy.path.ensure_ext(self.filepath, ".ipynb"))
        self.report({"INFO"}, f"Wrote {self.filepath}")
        return {"FINISHED"}


# ---------------------------------------------------------------------------- kernels

class PN_OT_kernel_add(CanvasOp, bpy.types.Operator):
    """Add a kernel definition to this canvas"""
    bl_idname = "pynodes.kernel_add"
    bl_label = "Add Kernel"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(items=[(k[0], k[1], k[2], k[3], k[4]) for k in KERNEL_KINDS], default="SSH")

    def execute(self, context):
        tree = context.space_data.edit_tree
        k = tree.kernels.add()
        k.kind = self.kind
        base = {"BLENDER": "blender", "PYTHON": "python", "KERNELSPEC": "jupyter", "SSH": "remote",
                "CONNECTION": "attached"}[self.kind]
        names = {x.name for x in tree.kernels}
        name, i = base, 2
        while name in names:
            name, i = f"{base}{i}", i + 1
        k.name = name
        tree.kernel_index = len(tree.kernels) - 1
        return {"FINISHED"}


class PN_OT_kernel_remove(CanvasOp, bpy.types.Operator):
    """Remove the selected kernel definition"""
    bl_idname = "pynodes.kernel_remove"
    bl_label = "Remove Kernel"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from ..kernels import runtime

        tree = context.space_data.edit_tree
        i = tree.kernel_index
        if 0 <= i < len(tree.kernels):
            runtime.shutdown_kernel(tree, tree.kernels[i].name)
            tree.kernels.remove(i)
            tree.kernel_index = max(0, i - 1)
        return {"FINISHED"}


ENV_STATUS = {"running": False, "log": ""}


class PN_OT_create_env(bpy.types.Operator):
    """Create a Python environment with ipykernel, numpy, matplotlib, pandas, pillow and requests (uses uv if
    installed). Python kernels use it when no interpreter is set"""
    bl_idname = "pynodes.create_env"
    bl_label = "Create Kernel Environment"

    def execute(self, context):
        from ..kernels import environment

        if ENV_STATUS["running"]:
            return {"CANCELLED"}
        env_dir = environment.managed_env_dir()
        cmds = environment.create_env_command(env_dir)
        ENV_STATUS.update(running=True, log="creating environment...")

        def work():
            log = []
            ok = True
            for c in cmds:
                log.append("$ " + " ".join(c))
                r = subprocess.run(c, capture_output=True, text=True, env=environment.login_env(),
                                   stdin=subprocess.DEVNULL)
                log.append((r.stdout + r.stderr)[-1500:])
                if r.returncode:
                    ok = False
                    break
            environment.has_ipykernel.cache_clear()
            ENV_STATUS.update(running=False, log=("Environment ready: " + environment.env_python(env_dir)) if ok
                              else "\n".join(log)[-3000:])

        threading.Thread(target=work, daemon=True).start()

        def poll():
            from ..kernels import runtime

            runtime.tag_all()
            return 0.5 if ENV_STATUS["running"] else None

        bpy.app.timers.register(poll, first_interval=0.5)
        return {"FINISHED"}


class PN_OT_format_cell(CanvasOp, bpy.types.Operator):
    """Format the selected cells' code with ruff (or black) if installed"""
    bl_idname = "pynodes.format_cell"
    bl_label = "Format Code"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from ..kernels import environment

        tool = environment.which("ruff")
        args = [tool, "format", "--stdin-filename", "cell.py", "-"] if tool else None
        if not tool:
            tool = environment.which("black")
            args = [tool, "-q", "-"] if tool else None
        if not args:
            self.report({"WARNING"}, "Install ruff or black to format code")
            return {"CANCELLED"}
        tree = context.space_data.edit_tree
        for n in tree.nodes:
            if n.bl_idname == "PNCellNode" and n.select and n.cell_type == "CODE":
                r = subprocess.run(args, input=n.code, capture_output=True, text=True, env=environment.login_env())
                if r.returncode == 0 and r.stdout:
                    n.code = r.stdout.rstrip("\n")
                else:
                    self.report({"WARNING"}, (r.stderr or "format failed")[:200])
        return {"FINISHED"}


class PN_OT_remove_input(CanvasOp, bpy.types.Operator):
    """Remove an input variable from the active cell"""
    bl_idname = "pynodes.remove_input"
    bl_label = "Remove Input"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty()

    def execute(self, context):
        n = context.space_data.edit_tree.nodes.active
        if n is not None and self.name in n.inputs:
            n.inputs.remove(n.inputs[self.name])
        return {"FINISHED"}


classes = (PN_OT_set_cell_kernel, PN_MT_cell_kernel, PN_OT_new_canvas, PN_OT_example_canvas, PN_OT_add_workspace, PN_OT_run_cell, PN_OT_run_selected, PN_OT_run_all, PN_OT_interrupt,
           PN_OT_restart_kernel, PN_OT_clear_outputs, PN_OT_add_cell, PN_OT_add_cell_below, PN_OT_canvas_click,
           PN_OT_edit_active, PN_OT_add_image, PN_OT_import_files, PN_FH_canvas, PN_OT_export_notebook,
           PN_OT_kernel_add, PN_OT_kernel_remove, PN_OT_create_env, PN_OT_format_cell, PN_OT_remove_input)
