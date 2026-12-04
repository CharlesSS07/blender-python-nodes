# PyNodes Research Canvas: notes for working on this repo

Blender extension (Blender 5.0+, developed on 5.3, Python 3.13) that draws Jupyter-style cells, outputs, images and video inside node editor nodes. See README.md for features and test commands.

## Testing
- Use an isolated profile: `export BLENDER_USER_RESOURCES=<scratch>/bres`. Its `extensions/user_default/pynodes` can be a symlink to the repo's `pynodes/` so edits apply without rebuilding.
- `.venv/` is the uv test env, defined in `pyproject.toml` + `uv.lock`; create it with `uv sync`. Pass `$PWD/.venv/bin/python` to the tests.
- Headless: `tests/test_headless.py` (kernels, value passing, outputs, save/reload, ipynb), `tests/test_editor.py` (editor keys via fake events), `tests/test_ssh.py HOST REMOTE_PY` (remote kernel, checks nothing is left running remotely).
- GPU drawing only works with a window: `tests/gui_harness.py --scene tests/scenes/X.py` opens Blender, runs cells, screenshots, quits. Look at the PNGs.
- Never use `--enable-event-simulate` for GUI runs: it blocks all real mouse/keyboard input and the window looks frozen to the user.
- Screenshots: never call `wm.redraw_timer` before `screen.screenshot_area` (it made every capture 1x1). An idle window may skip a single redraw: the harness tags redraws for 2 s before each shot and sets smooth_view = 0. It prints SHOT-EMPTY when a capture is blank.
- Using it like a person: `tools/ui` (launch, shot, zoom, click, drag, type, paste, key, drop) drives a Blender started with `--enable-event-simulate` through `tools/ui_server.py`. Real input is ignored by that Blender. Simulated events never set Blender's last-press time, so a real DOUBLE_CLICK never happens: the server dispatches the area's DOUBLE_CLICK keymap items itself, and launch spends the first (swallowed) right-click on the status bar. It targets the newest window, so dialogs work. Set PN_UI_PORT/PN_UI_PROFILE to run a second instance (8766 is taken on this machine). `examples/BRIEF.md` is the brief given to a second Claude that built `examples/*.blend` this way; its findings are in `examples/NOTES.md`.
- In shell one-liners, `pkill -f <pattern>` / `pgrep -f` match the shell running them. Use `[p]attern`.

## Hard-won facts
- View coordinates = `node.location_absolute * preferences.system.ui_scale` (ui_scale already includes retina). Calibrated layout constants live in `canvas/layout.py`; the node header is 20 node units.
- Visual language: every kernel has a color (`nodes.kernel_color`); headers, output sockets and wires use it. Notes (markdown) hide sockets and buttons; their content starts at TOP_NOTE = 30.
- Workspace: the "+" workspace menu (WORKSPACE_MT_add) is C-only and cannot be extended; the entry lives in the tab right-click menu (TOPBAR_MT_workspace_menu) and appends `pynodes/data/workspace.blend`.
- Python nodes cannot color their header (`Node.color_tag` is read-only, no `bl_` hook), so `draw.draw_header` paints it in the overlay and redraws the selection outline with theme colors `node_selected` / `node_active`. Everything drawn over a node must follow its 4-unit corner radius (`Rects.add(corners=)`, `Rects.ring`), or square corners poke out.
- `blf.dimensions` ignores trailing spaces, and glyph widths at small pixel sizes are not linear in size. Markdown spans are chained on rendered widths and a line is shrunk if it overflows.
- `gpu.texture.from_image` gives scene-linear values: draw with `IMAGE_SCENE_LINEAR_TO_REC709_SRGB`. Video frames (sRGB bytes) use `IMAGE`. `GPUTexture(data=)` only accepts FLOAT buffers; numpy -> Buffer is fast.
- `Image.gl_load(frame)` / `ImageTexture.evaluate` do not select movie frames. Video is decoded by the ffmpeg CLI on a thread. Never block the main thread on video threads (an earlier `thread.join` in draw froze Blender); the node's `playing` property drives the player, draw only reads.
- Worker threads must not read add-on preferences: `video.resolve_tools()` caches ffmpeg paths on the main thread.
- Brave headless (`--dump-dom`, `--screenshot`) hangs and phones home; it is excluded from browser detection. HTML tables render natively.
- Kernels die with Blender: `JPY_PARENT_PID` for local kernels, an atexit kill list, and for ssh a remote `sh` wrapper that kills the kernel when stdin (kept open by us) hits EOF.
- Values leaving the Blender kernel go through `blender_kernel.portable()` (Image -> array, mesh Object -> verts/faces dict).
- A cell's output socket carries the variable named like the socket if the cell assigns it at top level (`runtime.assigned_names`), else the last expression (`Out`).
- Blender splices a node dragged across a wire into it (insert-on-link, no per-tree switch; auto-offset is a global preference). `nodes._find_insertions` spots a->b replaced by a->x + x->b within 1 s (the changes arrive in separate `update` calls), restores the wire and puts auto-offset neighbours back.
- Canvases need `use_fake_user` or they vanish on save (0 users).

## Machine-specific
- A remote test kernel env exists on the GPU box at `~/.cache/pynodes-kernel` (conda, ipykernel + numpy, ~420 MB).
