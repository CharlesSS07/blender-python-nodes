# PyNodes Research Canvas: notes for working on this repo

Blender extension (Blender 5.0+, developed on 5.3, Python 3.13) that draws Jupyter-style cells, outputs, images and video inside node editor nodes. See README.md for features and test commands.

## Testing
- Use an isolated profile: `export BLENDER_USER_RESOURCES=<scratch>/bres`. Its `extensions/user_default/pynodes` can be a symlink to the repo's `pynodes/` so edits apply without rebuilding.
- `ENV/` is the uv test env (ipykernel, numpy, pandas, matplotlib, scikit-image). Pass `$PWD/ENV/bin/python` to the tests.
- Headless: `tests/test_headless.py` (kernels, value passing, outputs, save/reload, ipynb), `tests/test_editor.py` (editor keys via fake events), `tests/test_ssh.py HOST REMOTE_PY` (remote kernel, checks nothing is left running remotely).
- GPU drawing only works with a window: `tests/gui_harness.py --scene tests/scenes/X.py` opens Blender, runs cells, screenshots, quits. Look at the PNGs.
- Never use `--enable-event-simulate` for GUI runs: it blocks all real mouse/keyboard input and the window looks frozen to the user.
- In shell one-liners, `pkill -f <pattern>` / `pgrep -f` match the shell running them. Use `[p]attern`.

## Hard-won facts
- View coordinates = `node.location_absolute * preferences.system.ui_scale` (ui_scale already includes retina). Calibrated layout constants live in `canvas/layout.py`; the node header is 20 node units.
- Python nodes cannot color their header (`Node.color_tag` is read-only, no `bl_` hook), so `draw.draw_header` paints it in the overlay and redraws the selection outline with theme colors `node_selected` / `node_active`.
- `blf.dimensions` ignores trailing spaces, and glyph widths at small pixel sizes are not linear in size. Markdown spans are chained on rendered widths and a line is shrunk if it overflows.
- `gpu.texture.from_image` gives scene-linear values: draw with `IMAGE_SCENE_LINEAR_TO_REC709_SRGB`. Video frames (sRGB bytes) use `IMAGE`. `GPUTexture(data=)` only accepts FLOAT buffers; numpy -> Buffer is fast.
- `Image.gl_load(frame)` / `ImageTexture.evaluate` do not select movie frames. Video is decoded by the ffmpeg CLI on a thread. Never block the main thread on video threads (an earlier `thread.join` in draw froze Blender); the node's `playing` property drives the player, draw only reads.
- Worker threads must not read add-on preferences: `video.resolve_tools()` caches ffmpeg paths on the main thread.
- Brave headless (`--dump-dom`, `--screenshot`) hangs and phones home; it is excluded from browser detection. HTML tables render natively.
- Kernels die with Blender: `JPY_PARENT_PID` for local kernels, an atexit kill list, and for ssh a remote `sh` wrapper that kills the kernel when stdin (kept open by us) hits EOF.
- Values leaving the Blender kernel go through `blender_kernel.portable()` (Image -> array, mesh Object -> verts/faces dict).
- A cell's output socket carries the variable named like the socket if the cell assigns it at top level (`runtime.assigned_names`), else the last expression (`Out`).
- Canvases need `use_fake_user` or they vanish on save (0 users).

## Machine-specific
- A remote test kernel env exists on the GPU box at `~/.cache/pynodes-kernel` (conda, ipykernel + numpy, ~420 MB).
