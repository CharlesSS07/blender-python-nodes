"""SSH kernel test: blender -b --python tests/test_ssh.py -- HOST REMOTE_PYTHON [LOCAL_PYTHON]"""
import importlib
import sys
import subprocess
import time

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
HOST, RPY = args[0], args[1]
LPY = args[2] if len(args) > 2 else ""
pkg = next(m for m in sys.modules if m.endswith(".pynodes") and m.startswith("bl_ext"))
runtime = importlib.import_module(pkg + ".kernels.runtime")
fails = []


def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)


tree = bpy.data.node_groups.new("S", "PNCanvasTree")
tree.ensure_kernels()
if LPY:
    tree.kernels["python"].python = LPY
k = tree.kernels.add()
k.name, k.kind, k.host, k.remote_python = "gpu", "SSH", HOST, RPY

a = tree.nodes.new("PNCellNode")
a.kernel = "gpu"
a.code = "import socket, numpy as np\nhost = socket.gethostname()\nprint(host)\narr = np.arange(6).reshape(2, 3) * 7\nfiles = !ls / | head -3\nprint(len(files))\narr"
a.out_name = "arr"
b = tree.nodes.new("PNCellNode")
b.kernel = "python"
b.code = "print('local got', arr.sum(), arr.shape)"
b.location = (600, 0)
tree.links.new(a.outputs[0], b.inputs.new("PNSocket", "arr"))


def pump_until(cond, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        runtime.pump()
        if cond():
            return True
        time.sleep(0.05)
    return False


runtime.run_cells(tree, [b.uid], include_upstream=True)
done = pump_until(lambda: not runtime.JOBS and a.state in ("DONE", "ERROR") and b.state in ("DONE", "ERROR"), 120)
out_a = "\n".join(r.text for r in a.results)
out_b = "\n".join(r.text for r in b.results)
print("A:", a.state, repr(out_a[:300]))
print("B:", b.state, repr(out_b[:300]))
check(done, "finished")
remote_name = subprocess.run(["ssh", "-o", "BatchMode=yes", HOST, "hostname"], capture_output=True, text=True).stdout.strip()
check(a.state == "DONE" and remote_name and out_a.startswith(remote_name), "remote cell ran on " + remote_name)
check("3" in out_a, "remote ! capture")
check("local got 105 (2, 3)" in out_b, "remote value passed to local kernel")
runtime.shutdown_all()
time.sleep(3)
import subprocess
left = subprocess.run(["ssh", "-o", "BatchMode=yes", HOST, "pgrep -f [p]ynodes-kernel/bin/python.*ipykernel_launcher || true"], capture_output=True, text=True).stdout.strip()
check(not left, "remote kernel gone after shutdown: " + left)
print("RESULT", "OK" if not fails else f"FAILED {fails}")
