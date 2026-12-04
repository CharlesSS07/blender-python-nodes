"""Headless integration test. Run:
  BLENDER_USER_RESOURCES=<profile with the extension installed> blender -b --python tests/test_headless.py -- <python-with-ipykernel>
"""
import os
import sys
import time
import tempfile
import traceback

import bpy

PY = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else ""
pkg = next(m for m in sys.modules if m.endswith(".pynodes") and m.startswith("bl_ext"))
import importlib
runtime = importlib.import_module(pkg + ".kernels.runtime")
fails = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def wait(tree, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        runtime.pump()
        if not runtime.JOBS and all(not rt.busy() for rt in runtime.RUNTIMES.values()) and runtime.EVENTS.empty():
            # let html renders finish too
            cells = [n for n in tree.nodes if n.bl_idname == "PNCellNode"]
            if not any(r.pending for n in cells for r in n.results):
                return True
        time.sleep(0.02)
    return False


tree = bpy.data.node_groups.new("Test", "PNCanvasTree")
tree.ensure_kernels()
tree.kernels["python"].python = PY


def cell(code, kernel="", y=0):
    n = tree.nodes.new("PNCellNode")
    n.code = code
    n.kernel = kernel
    n.location = (0, y)
    return n


A = cell("import numpy as np\nx = np.arange(5)\nprint('hi from python')\nx * 2", y=0)
A.out_name = "arr"
B = cell("!echo shell-ok\nfiles = !ls /\nprint(len(files) > 3)", y=-200)
C = cell("import matplotlib.pyplot as plt\nplt.plot([1, 3, 2])\nplt.title('t')\nplt.show()", y=-400)
D = cell("import pandas as pd\npd.DataFrame({'a': [1, 2], 'b': [3.5, 4.25]})", y=-600)
E = cell("bpy.ops.mesh.primitive_monkey_add()\nprint('objs', len(bpy.data.objects))\n!echo blender-shell\n"
         "C.active_object.name", kernel="blender", y=-800)
F = cell("float(arr.sum()), type(arr).__name__", kernel="blender", y=-1000)
G = cell("def f():\n    return 1/0\nf()", y=-1200)
H = cell("from IPython.display import Markdown, display\ndisplay(Markdown('# Title\\n\\n- **bold** item'))\n"
         "import sys\nprint('err line', file=sys.stderr)", y=-1400)
I = cell("for i in range(3):\n    print(f'\\rprogress {i}', end='')\nprint()", y=-1600)
# link A.arr -> F.arr (cross kernel: python -> blender)
s = F.inputs.new("PNSocket", "arr")
tree.links.new(A.outputs[0], s)

runtime.run_cells(tree, [n.uid for n in (A, B, C, D, E, F, G)])
ok = wait(tree, 120)
check(H.state == "IDLE", "cells after an error in the same run are not executed")
runtime.run_cells(tree, [H.uid, I.uid])
ok = wait(tree, 60) and ok
check(ok, "all jobs finished")


def texts(n):
    return [(r.kind, r.text[:200], r.image.name if r.image else None) for r in n.results]


for n in (A, B, C, D, E, F, G, H, I):
    print(n.name, n.state, n.execution_count, texts(n))

check(A.state == "DONE" and any("hi from python" in r.text for r in A.results), "python stdout")
check(any(r.kind == "TEXT" and "array([0, 2, 4, 6, 8])" in r.text for r in A.results), "python result repr")
check(any("shell-ok" in r.text for r in B.results) and any("True" in r.text for r in B.results), "shell ! and x = !")
check(any(r.kind == "IMAGE" and r.image is not None for r in C.results), "matplotlib image")
check(any(r.kind == "HTML" for r in D.results), "html output")
htmltable = importlib.import_module(pkg + ".canvas.htmltable")
tab = next((htmltable.parse(r.html) for r in D.results if r.kind == "HTML"), None)
check(tab is not None and len(tab.rows) == 3 and tab.rows[1][1][1][0] == "1", "dataframe parsed as native table")
check(any("objs 4" in r.text for r in E.results[:1]), "blender kernel output order")
check(E.state == "DONE" and any("Suzanne" in r.text for r in E.results), "blender kernel result")
check(any("blender-shell" in r.text for r in E.results), "blender kernel shell")
check(any("20.0" in r.text and "ndarray" in r.text for r in F.results), "cross-kernel value transfer")
check(G.state == "ERROR" and any(r.kind == "ERROR" and "ZeroDivisionError" in r.text for r in G.results),
      "error traceback")
check(any(r.kind == "MARKDOWN" and "Title" in r.text for r in H.results), "markdown display")
check(any(r.stream == "stderr" for r in H.results), "stderr stream")
check(any(r.text.strip() == "progress 2" for r in I.results), "carriage return handling")

# rerun A only -> F stale? F depends on A; running F alone after kernel restart reruns A
runtime.restart_kernel(tree, "python")
wait(tree, 30)
runtime.run_cells(tree, [F.uid])
wait(tree, 60)
check(A.run_session == runtime.session_of(tree, "python") and F.state == "DONE", "stale upstream rerun")

check("earlier kernel session" in runtime.cell_status_text(B), "restart marks cells as from an earlier session")
B.out_name = "files_renamed"
check("output renamed" in runtime.cell_status_text(B) and B.is_stale(runtime.session_of(tree, "python")),
      "renaming the output socket makes the cell stale")
R = cell("a = render(resolution=(32, 24), samples=1, engine='CYCLES', array=True)\n(a.shape, str(a.dtype), math.pi > 3)",
         kernel="blender", y=-2400)
runtime.run_cells(tree, [R.uid])
wait(tree, 120)
check(any("(24, 32, 4)" in r.text and "float32" in r.text and "True" in r.text for r in R.results),
      "render(array=True) gives a float array; math preloaded")
tree.nodes.remove(R)
# Run All in reading order still runs a definer placed lower on the canvas before the cell that reads it
U = cell("zz_total = zz_base * 2\nzz_total", y=-2600)
D = cell("zz_base = 21", y=-2800)
order = runtime.plan(tree, [n.uid for n in runtime.reading_order(tree, [U, D])])
check(order.index(D.uid) < order.index(U.uid), "namespace dependency orders Run All")
runtime.run_cells(tree, [U.uid])
wait(tree, 60)
check(D.state == "DONE" and any("42" in r.text for r in U.results), "running a cell pulls in the stale definer")
tree.nodes.remove(U)
tree.nodes.remove(D)
md = importlib.import_module(pkg + ".canvas.markdown")
spans = [sp.text for ln in md.layout("keep red_wax and snake_case, but _this_ is italic", 600).lines for sp in ln.spans]
check(any("red_wax" in t for t in spans) and "this" in spans, "markdown keeps intraword underscores")

# kernels started before the first save follow the .blend to its folder
W = cell("import os\nos.getcwd()", y=-2000)
WB = cell("import os\nos.getcwd()", kernel="blender", y=-2200)
runtime.run_cells(tree, [W.uid, WB.uid])
wait(tree, 60)
c_name = C.name
path = os.path.realpath(os.path.join(tempfile.mkdtemp(), "t.blend"))
bpy.ops.wm.save_as_mainfile(filepath=path)
runtime.run_cells(tree, [W.uid, WB.uid])
wait(tree, 60)
check(all(any(os.path.dirname(path) in r.text for r in n.results) for n in (W, WB)), "kernels follow the first save")
for n in (W, WB):
    tree.nodes.remove(n)
bpy.ops.wm.save_mainfile()

# persistence
runtime.shutdown_all()
bpy.ops.wm.open_mainfile(filepath=path)
t2 = bpy.data.node_groups["Test"]
cells = {n.name: n for n in t2.nodes if n.bl_idname == "PNCellNode"}
img_ok = any(r.kind == "IMAGE" and r.image is not None and r.image.packed_file is not None
             for r in cells[c_name].results) if c_name in cells else False
check(img_ok, "image output persisted (packed)")
check(len(cells) == 9, "cells persisted")

# notebook export/import roundtrip
ops = importlib.import_module(pkg + ".canvas.ops")
nb = os.path.join(tempfile.mkdtemp(), "x.ipynb")
ops.export_notebook(t2, nb)
made = ops.import_notebook(t2, nb, (2000, 0))
check(len(made) == 9 and any(r.kind == "IMAGE" for n in made for r in n.results), "ipynb roundtrip")

# dragging a cell across a wire must not splice it into the wire (Blender's insert-on-link)
cn = importlib.import_module(pkg + ".canvas.nodes")
ti = bpy.data.node_groups.new("Ins", "PNCanvasTree")
ia, ix, ib = (ti.nodes.new("PNCellNode") for _ in range(3))
iadd = [s for s in ib.inputs if s.bl_idname == "PNAddSocket"][0]
ti.links.new(ia.outputs[0], iadd)
cn._promote_add_links()
ti.update()
before = {cn._link_key(l) for l in ti.links}
dst = ti.links[0].to_socket
ti.links.remove(ti.links[0])
ti.links.new(ia.outputs[0], [s for s in ix.inputs if s.bl_idname == "PNAddSocket"][0])
ti.links.new(ix.outputs[0], dst)
ti.update()
cn._promote_add_links()
check({cn._link_key(l) for l in ti.links} == before and not any(s.bl_idname == "PNSocket" for s in ix.inputs),
      "insert-on-link is undone")

runtime.shutdown_all()
print("RESULT", "OK" if not fails else f"{len(fails)} FAILED: {fails}")
