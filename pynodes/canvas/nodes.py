"""Canvas node tree, sockets, kernel definitions, cells, image and video nodes."""

import hashlib
import os
import uuid

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, PointerProperty, StringProperty)

from . import layout

TREE_ID = "PNCanvasTree"


def new_uid():
    return uuid.uuid4().hex[:12]


def code_hash(text):
    return hashlib.sha1(text.encode("utf8", "replace")).hexdigest()[:16]


def tag_redraw():
    wm = bpy.context.window_manager
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "NODE_EDITOR":
                area.tag_redraw()


# ---------------------------------------------------------------------------- kernels

KERNEL_KINDS = [
    ("BLENDER", "Blender", "Run inside Blender's own Python (bpy available, runs on the UI thread)", "BLENDER", 0),
    ("PYTHON", "Python", "A local Python interpreter with ipykernel", "SCRIPT", 1),
    ("KERNELSPEC", "Jupyter Kernel", "An installed Jupyter kernelspec (Python envs, R, Julia, ...)", "CONSOLE", 2),
    ("SSH", "SSH Remote", "ipykernel on another machine, tunneled over ssh", "URL", 3),
    ("CONNECTION", "Connection File", "Attach to a running kernel through its connection file", "LINKED", 4),
]


# Every kernel has a color. Cell headers, output sockets and wires use it, so the canvas shows at a
# glance where code runs and where data crosses from one kernel to another.
KIND_COLORS = {
    "PYTHON": (0.32, 0.62, 0.98),
    "BLENDER": (0.98, 0.58, 0.22),
    "SSH": (0.72, 0.48, 0.98),
    "KERNELSPEC": (0.27, 0.80, 0.70),
    "CONNECTION": (0.95, 0.45, 0.65),
}
EXTRA_COLORS = [(0.72, 0.48, 0.98), (0.27, 0.80, 0.70), (0.95, 0.45, 0.65), (0.90, 0.80, 0.30),
                (0.50, 0.82, 0.42), (0.40, 0.85, 0.95)]
IMAGE_COLOR = (0.36, 0.78, 0.74)
VIDEO_COLOR = (0.55, 0.62, 0.98)
NOTE_COLOR = (0.93, 0.80, 0.45)


def kernel_color(tree, name):
    """RGB of a kernel: its chosen color, else one picked from its kind (and position for repeats)."""
    if tree is None or not name:
        return KIND_COLORS["PYTHON"]
    k = tree.kernels.get(name)
    if k is None:
        return (0.55, 0.57, 0.62)
    c = tuple(k.color)
    if sum(c) > 0.001:
        return c
    same = [x for x in tree.kernels if x.kind == k.kind]
    idx = next((i for i, x in enumerate(same) if x.name == name), 0)
    if idx == 0 and k.kind in KIND_COLORS:
        return KIND_COLORS[k.kind]
    return EXTRA_COLORS[(list(tree.kernels).index(k)) % len(EXTRA_COLORS)]


def node_color(node):
    """Identity color of a canvas node (kernel color for code cells)."""
    if node.bl_idname == "PNCellNode":
        if node.cell_type == "MARKDOWN":
            return NOTE_COLOR
        return kernel_color(node.id_data, node.resolved_kernel())
    if node.bl_idname == "PNImageNode":
        return IMAGE_COLOR
    if node.bl_idname == "PNVideoNode":
        return VIDEO_COLOR
    return (0.6, 0.6, 0.6)


def _kernelspec_search(self, context, edit_text):
    from ..kernels import jupyter

    return [(name, spec["display_name"]) for name, spec in jupyter.find_kernelspecs().items()
            if edit_text.lower() in name.lower() or edit_text.lower() in spec["display_name"].lower()]


class PNKernelDef(bpy.types.PropertyGroup):
    kind: EnumProperty(name="Kind", items=KERNEL_KINDS, default="PYTHON")
    python: StringProperty(name="Interpreter", subtype="FILE_PATH",
                           description="Python with ipykernel installed. Empty: use the add-on preference or "
                                       "auto-detect")
    spec: StringProperty(name="Kernelspec", search=_kernelspec_search,
                         description="Name of an installed Jupyter kernelspec")
    host: StringProperty(name="Host", description="ssh destination, e.g. user@gpu-box (uses your ~/.ssh/config)")
    remote_python: StringProperty(name="Remote Python", default="python3",
                                  description="Interpreter on the remote machine that has ipykernel")
    remote_cwd: StringProperty(name="Remote Directory", description="Working directory on the remote machine")
    connection_file: StringProperty(name="Connection File", subtype="FILE_PATH")
    cwd: StringProperty(name="Working Directory", subtype="DIR_PATH",
                        description="Working directory for the kernel. Empty: the .blend file's folder")
    color: FloatVectorProperty(name="Color", subtype="COLOR", size=3, min=0.0, max=1.0, default=(0.0, 0.0, 0.0),
                               update=lambda s, c: tag_redraw(),
                               description="Color of this kernel's cells and wires. Black: automatic")


# ---------------------------------------------------------------------------- tree & sockets

class PNCanvasTree(bpy.types.NodeTree):
    """2D research canvas: code cells, outputs, images and video"""
    bl_idname = TREE_ID
    bl_label = "Research Canvas"
    bl_icon = "CONSOLE"

    kernels: CollectionProperty(type=PNKernelDef)
    kernel_index: IntProperty()
    default_kernel: StringProperty(name="Default Kernel",
                                   description="Kernel used by cells that do not choose one")

    def update(self):
        # links dropped on a cell's "+" socket become named inputs (deferred: no edits during update)
        for link in self.links:
            if link.to_socket.bl_idname == "PNAddSocket":
                if not bpy.app.timers.is_registered(_promote_add_links):
                    bpy.app.timers.register(_promote_add_links, first_interval=0.0)
                break

    def ensure_kernels(self):
        if not self.use_fake_user:
            self.use_fake_user = True
        if len(self.kernels) == 0:
            k = self.kernels.add()
            k.name = "python"
            k.kind = "PYTHON"
            k = self.kernels.add()
            k.name = "blender"
            k.kind = "BLENDER"
            self.default_kernel = "python"


def _promote_add_links():
    for tree in bpy.data.node_groups:
        if tree.bl_idname != TREE_ID:
            continue
        for link in list(tree.links):
            if link.to_socket.bl_idname != "PNAddSocket":
                continue
            node = link.to_node
            src = link.from_socket
            base = layout.sanitize_identifier(src.name if src.name not in ("", "out") else src.node.label or
                                              src.node.name)
            name = base
            existing = {s.name for s in node.inputs}
            i = 2
            while name in existing:
                name = f"{base}{i}"
                i += 1
            sock = node.inputs.new("PNSocket", name)
            tree.links.remove(link)
            tree.links.new(src, sock)
            # keep the "+" socket last
            add_idx = [i for i, s in enumerate(node.inputs) if s.bl_idname == "PNAddSocket"]
            if add_idx:
                node.inputs.move(add_idx[0], len(node.inputs) - 1)
    return None


class PNSocket(bpy.types.NodeSocket):
    """A python value. On a cell input, the socket name is the variable it is assigned to"""
    bl_idname = "PNSocket"
    bl_label = "Value"

    def draw(self, context, layout_, node, text):
        if self.is_output:
            layout_.label(text=text)
        else:
            row = layout_.row(align=True)
            row.label(text=text, icon="DOT" if self.is_linked else "NONE")

    def draw_color(self, context, node):
        # outputs carry the producing node's color, inputs the receiving cell's kernel color, so a wire
        # between two kernels is drawn as a gradient from one color to the other
        return (*node_color(node), 1.0)

    @classmethod
    def draw_color_simple(cls):
        return (0.38, 0.69, 0.94, 1.0)


class PNAddSocket(bpy.types.NodeSocket):
    """Drop a link here to add an input variable"""
    bl_idname = "PNAddSocket"
    bl_label = "Add Input"

    def draw(self, context, layout_, node, text):
        layout_.label(text="+ input", icon="NONE")

    def draw_color(self, context, node):
        return (0.5, 0.5, 0.5, 0.5)

    @classmethod
    def draw_color_simple(cls):
        return (0.5, 0.5, 0.5, 0.5)


# ---------------------------------------------------------------------------- outputs

OUTPUT_KINDS = [(k, k.title(), "") for k in ("STREAM", "TEXT", "ERROR", "IMAGE", "HTML", "MARKDOWN", "VIDEO")]


class PNOutput(bpy.types.PropertyGroup):
    oid: StringProperty()
    kind: EnumProperty(items=OUTPUT_KINDS)
    stream: StringProperty()
    text: StringProperty()
    html: StringProperty()
    image: PointerProperty(type=bpy.types.Image)
    owned: BoolProperty(default=False)
    scale: FloatProperty(default=1.0)
    display_id: StringProperty()
    path: StringProperty()
    pending: BoolProperty(default=False)


class PNCanvasNode:
    @classmethod
    def poll(cls, ntree):
        return ntree.bl_idname == TREE_ID


def _kernel_search(self, context, edit_text):
    tree = self.id_data
    return [k.name for k in tree.kernels if edit_text.lower() in k.name.lower()]


def _out_name_update(self, context):
    if self.outputs:
        name = layout.sanitize_identifier(self.out_name) or "out"
        if self.out_name != name:
            self.out_name = name
            return
        if self.outputs[0].name != name:
            self.outputs[0].name = name
            if self.run_hash:
                self.run_hash = "renamed"  # the socket now names a different value: run the cell again before use


def _cell_type_update(self, context):
    note = self.cell_type == "MARKDOWN"
    for s in list(self.inputs) + list(self.outputs):
        if not s.is_linked or not note:
            s.hide = note
    tag_redraw()


CELL_STATES = [(k, k.title(), "") for k in ("IDLE", "QUEUED", "RUNNING", "DONE", "ERROR")]


class PNCellNode(PNCanvasNode, bpy.types.Node):
    """A code or markdown cell. Runs on a kernel and shows its outputs"""
    bl_idname = "PNCellNode"
    bl_label = "Cell"
    bl_icon = "CONSOLE"
    bl_width_default = 560
    bl_width_min = 200
    bl_width_max = 6000

    uid: StringProperty()
    code: StringProperty(name="Code", update=lambda s, c: tag_redraw())
    cell_type: EnumProperty(name="Type", items=[("CODE", "Code", "", "CONSOLE", 0),
                                                ("MARKDOWN", "Markdown", "", "TEXT", 1)], default="CODE",
                            update=_cell_type_update)
    kernel: StringProperty(name="Kernel", search=_kernel_search,
                           description="Kernel this cell runs on. Empty: the canvas default")
    results: CollectionProperty(type=PNOutput)
    execution_count: IntProperty()
    state: EnumProperty(items=CELL_STATES, default="IDLE")
    run_hash: StringProperty()
    run_session: StringProperty()
    elapsed: FloatProperty()
    show_code: BoolProperty(name="Show Code", default=True)
    show_output: BoolProperty(name="Show Output", default=True)
    max_lines: IntProperty(name="Max Output Lines", default=60, min=1,
                           description="Long text outputs show their last lines")
    out_name: StringProperty(name="Output Name", default="out", update=_out_name_update,
                             description="Name of the result socket. It carries the variable of this name if the cell "
                                         "defines one, otherwise the value of the last expression")

    def init(self, context):
        self.uid = new_uid()
        self.outputs.new("PNSocket", "out")
        self.inputs.new("PNAddSocket", "+")

    def copy(self, node):
        self.uid = new_uid()
        self.state = "IDLE"
        self.run_session = ""
        # outputs reference images: duplicate references, do not share ownership
        for r in self.results:
            r.owned = False

    def free(self):
        from ..render import outputs

        outputs.clear_outputs(self)
        from . import editor

        editor.stop_if_editing(self)

    def resolved_kernel(self):
        tree = self.id_data
        name = self.kernel or tree.default_kernel
        if not name and len(tree.kernels):
            name = tree.kernels[0].name
        return name

    def is_stale(self, session_id):
        return self.run_session != session_id or self.run_hash != code_hash(self.code)

    def draw_buttons(self, context, lay):
        from ..kernels import runtime

        if self.cell_type == "MARKDOWN":
            # notes have no chrome: the header shows the title, double-click edits
            layout.reserve(lay, layout.cell_content_height(self))
            return
        row = lay.row(align=True)
        if self.state in ("RUNNING", "QUEUED"):
            op = row.operator("pynodes.interrupt", text="", icon="SNAP_FACE")
            op.kernel = self.resolved_kernel()
        else:
            row.operator("pynodes.run_cell", text="", icon="PLAY").uid = self.uid
        row.separator()
        sub = row.row(align=True)
        sub.alignment = "LEFT"
        sub.label(text=runtime.cell_status_text(self), icon=runtime.cell_status_icon(self))
        row.separator()
        k = row.row(align=True)
        k.scale_x = 0.9
        k.context_pointer_set("pn_cell", self)
        k.menu("PN_MT_cell_kernel", text=self.resolved_kernel(), icon="NODE_COMPOSITING")
        row.prop(self, "show_code", text="", icon="HIDE_OFF" if self.show_code else "HIDE_ON", emboss=False)
        row.operator("pynodes.clear_outputs", text="", icon="X", emboss=False).uid = self.uid
        layout.reserve(lay, layout.cell_content_height(self))

    def draw_buttons_ext(self, context, lay):
        lay.prop(self, "cell_type")
        lay.context_pointer_set("pn_cell", self)
        lay.menu("PN_MT_cell_kernel", text=self.resolved_kernel(), icon="NODE_COMPOSITING")
        lay.prop(self, "out_name")
        lay.prop(self, "max_lines")
        lay.prop(self, "show_code")
        lay.prop(self, "show_output")

    def draw_label(self):
        return layout.cell_label(self)


# ---------------------------------------------------------------------------- media

class PNImageNode(PNCanvasNode, bpy.types.Node):
    """An image on the canvas. Linking it into a cell passes the file path"""
    bl_idname = "PNImageNode"
    bl_label = "Image"
    bl_icon = "IMAGE_DATA"
    bl_width_default = 360
    bl_width_min = 60
    bl_width_max = 8000

    image: PointerProperty(type=bpy.types.Image, update=lambda s, c: tag_redraw())

    def init(self, context):
        self.outputs.new("PNSocket", "image")

    def draw_buttons(self, context, lay):
        if self.image is None:
            lay.template_ID(self, "image", open="image.open")
        layout.reserve(lay, layout.image_content_height(self))

    def draw_buttons_ext(self, context, lay):
        lay.template_ID(self, "image", open="image.open")
        if self.image:
            from ..render import exr

            lay.label(text="{} x {}".format(*exr.image_size(self.image)))
            lay.prop(self.image, "filepath", text="")

    def draw_label(self):
        if self.image:
            return self.image.name
        return "Image"

    def value_path(self):
        img = self.image
        if img is None:
            return None
        path = bpy.path.abspath(img.filepath, library=img.library) if img.filepath else ""
        if path and os.path.exists(path):
            return os.path.normpath(path)
        # packed or generated: write a copy so external kernels can read it
        from ..render import cache

        out = cache.path_for(f"image-{img.name}.png")
        img.save(filepath=out) if img.packed_file is None else _save_packed(img, out)
        return out


def _save_packed(img, out):
    with open(out, "wb") as f:
        f.write(img.packed_file.data)


class PNVideoNode(PNCanvasNode, bpy.types.Node):
    """A video on the canvas, played with ffmpeg. Linking it into a cell passes the file path"""
    bl_idname = "PNVideoNode"
    bl_label = "Video"
    bl_icon = "FILE_MOVIE"
    bl_width_default = 480
    bl_width_min = 80
    bl_width_max = 8000

    filepath: StringProperty(name="File", subtype="FILE_PATH", update=lambda s, c: tag_redraw())
    playing: BoolProperty(name="Playing", default=False, update=lambda s, c: s.sync_player())
    loop: BoolProperty(name="Loop", default=True, update=lambda s, c: s.sync_player())

    def sync_player(self):
        from ..render import video

        path = self.abspath()
        if path:
            p = video.player(path)
            p.loop = self.loop
            p.play() if self.playing else p.pause()
        tag_redraw()

    def init(self, context):
        self.outputs.new("PNSocket", "video")

    def draw_buttons(self, context, lay):
        from ..render import video

        row = lay.row(align=True)
        row.prop(self, "playing", text="", icon="PAUSE" if self.playing else "PLAY")
        info = video.info_for(self.abspath())
        row.label(text=video.status_text(self.abspath(), info))
        if not self.filepath:
            lay.prop(self, "filepath", text="")
        layout.reserve(lay, layout.video_content_height(self, info))

    def draw_buttons_ext(self, context, lay):
        lay.prop(self, "filepath")
        lay.prop(self, "loop")

    def draw_label(self):
        return os.path.basename(self.filepath) if self.filepath else "Video"

    def abspath(self):
        return os.path.normpath(bpy.path.abspath(self.filepath)) if self.filepath else ""

    def value_path(self):
        return self.abspath() or None


classes = (PNKernelDef, PNCanvasTree, PNSocket, PNAddSocket, PNOutput, PNCellNode, PNImageNode, PNVideoNode)
