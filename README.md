# PyNodes Research Canvas

A Blender extension that turns the node editor into a 2D research canvas. Code cells, their outputs, images, videos and notes live side by side on one zoomable surface. Cells run on Jupyter kernels: a local Python environment, the Blender process itself, any installed Jupyter kernelspec, or a machine you reach over ssh.

The canvas is the main idea. Links between cells are optional: use them when one cell needs another cell's result, and ignore them otherwise.

Requires Blender 5.0 or newer (developed on 5.3).

![overview of a canvas with several workspaces](docs/images/overview.jpg)

## What it does

**Cells that feel like JupyterLab.** Syntax-highlighted code drawn inside the node, edited in place. Outputs render below the code: text with ANSI colors, tracebacks, pandas tables, matplotlib figures, PNG/JPEG/SVG, HTML, markdown and video. `IPython.display` works, including `update_display` and `clear_output`.

**Several kernels on one canvas, color coded.** Each cell picks its kernel, and each kernel has a color: python cells are blue, Blender cells orange, remote and other kernels get their own colors. The header, the output socket and the wires carry that color, so you can see at a glance where code runs and where data crosses from one kernel to another. Notes are gold, image and video nodes teal and violet. Values pass between kernels through links: the input socket becomes a variable in the receiving cell. When a value leaves the Blender kernel, Blender data is converted into plain arrays (images become `(H, W, 4)` float arrays, mesh objects become `verts`/`faces`/`matrix_world`).

![numpy mesh into Blender, rendered, and read back](docs/images/mesh.jpg)

**Blender as a kernel.** The `blender` kernel runs cells inside Blender with `bpy`, `C`, `D`, `np` and `mathutils` already imported. `render()` renders the current scene and shows the result in the cell. Cells on this kernel can build scenes, set up materials and cameras, and hand results to the other kernels.

**Shell commands.** `!cmd` runs a shell command and streams its output. `files = !ls *.csv` captures output lines into a variable. `{expr}` and `$var` expand Python values into the command. `%pip`, `%cd`, `%env` and `%time` work in the Blender kernel. Regular kernels use IPython's own versions.

![download with curl, then pandas and matplotlib](docs/images/data.jpg)

![ffmpeg called from a cell, the video plays inline](docs/images/shell.jpg)

**Remote kernels over ssh.** Add a kernel of kind SSH with a host and a remote Python that has `ipykernel` installed. The extension forwards the kernel ports through ssh and starts the kernel remotely. The remote kernel stops when the ssh connection closes for any reason, so a crash on your side does not leave processes running on the server.

![a cell running on a GPU machine, plotted locally](docs/images/remote.jpg)

**A reference board.** Drag images and videos from Finder or Explorer onto the canvas and they pack into rows. Videos play inline (decoded with ffmpeg). An image node linked into a cell passes its file path. Notebooks (`.ipynb`), `.py` and `.md` files, data files (csv, parquet, json, npy, h5, pickle and others) and 3D files can also be dropped and turn into cells.

![every HDRI that ships with Blender on a board, one read by the Blender kernel and analyzed in python](docs/images/board.jpg)

**Saved with the .blend file.** Code, outputs and images are stored in the .blend, so a canvas reopens with its results. Notebooks can be imported and exported.

## Install

```
git clone https://github.com/CharlesSS07/blender-python-nodes.git
cd blender-python-nodes
tools/build.sh install
```

`tools/build.sh` downloads the pyzmq wheels, builds `dist/pynodes-<version>.zip` with `blender -c extension build`, and installs it into Blender's `user_default` repository. Set `BLENDER=/path/to/blender` if Blender is not at `/Applications/Blender.app`. You can also install the zip by hand from Edit > Preferences > Get Extensions > Install from Disk.

Then in Blender, right-click any workspace tab at the top of the window and choose **Add Research Canvas Workspace**. It opens a full-window canvas with a short welcome note. You can also switch any area to the **Research Canvas** editor (listed with the other node editors).

To see a filled-in canvas, choose **Add > Example Canvas** (or the Example Canvas button on an empty canvas). It builds the canvas in the screenshots above, minus the ssh section, and runs it. The example renders in a scene of its own called "Example", so your scenes are left alone, and it writes its downloads to the extension's cache folder.

### Python for the `python` kernel

The `python` kernel needs an interpreter with `ipykernel`. On first use the extension looks for one (an active conda or virtualenv, `python3` on your login PATH, and common install locations). If none is found, the Kernels panel in the sidebar has a **Create Kernel Environment** button that builds one with uv (or venv + pip) and installs ipykernel, numpy, matplotlib, pandas, pillow and requests. You can point a kernel at any interpreter in the same panel.

Optional tools:

- `ffmpeg` and `ffprobe` for video playback.
- Chrome, Chromium, Edge or Vivaldi to render rich HTML outputs to images. Without a browser, HTML tables still render natively, and other HTML can be opened in your browser with a double-click. Brave is not used: its headless mode hangs.
- `ruff` or `black` for Format Code.

## Using it

| Action | Keys |
| --- | --- |
| Edit a cell | double-click the code, or Enter with the cell active |
| Run and leave editing | Shift+Enter |
| Run and keep editing | Cmd+Enter (Ctrl+Enter on Linux/Windows) |
| Run and add a cell below | Alt+Enter |
| Leave editing | Esc, or click outside the cell |
| Run selected cells | Shift+Enter with cells selected |
| Add a cell | Shift+Alt+A, or the header buttons |
| Comment / uncomment | Cmd+/ |
| Undo / redo inside a cell | Cmd+Z / Cmd+Shift+Z |
| Open an image output large | double-click it |
| Play / pause a video | double-click it |

Run All in the header runs every code cell. Upstream cells that are stale (code changed or never ran in the current kernel session) run first. Without links, cells run in reading order: top to bottom, then left to right.

To pass a value, drag a link from a cell's output socket to the `+ input` socket of another cell. The input is named after the source socket and can be renamed in the sidebar. The output socket carries the variable it is named after when the cell assigns one, and otherwise the value of the cell's last expression.

The sidebar (N) has the kernel list, the active cell's settings and canvas tools (import and export notebooks, create a kernel environment).

## Limitations

- Cells on the `blender` kernel run on Blender's main thread, so the UI waits while they run. Long work belongs in the `python` kernel or a remote one.
- The zoom range is limited by Blender's node editor. Below a certain zoom, code is drawn as bars instead of text.
- Rich HTML (anything that is not a table) needs a Chromium-based browser to render inside the canvas.
- Video needs ffmpeg and is decoded at up to 1280 px wide.

## Development

```
uv venv ENV && uv pip install --python ENV/bin/python ipykernel numpy pandas matplotlib pillow requests scipy scikit-image
export BLENDER_USER_RESOURCES=/tmp/pynodes-profile   # isolated Blender profile for tests
tools/build.sh install

# headless tests
blender -b --python tests/test_headless.py -- $PWD/ENV/bin/python
blender -b --python tests/test_editor.py
blender -b --python tests/test_ssh.py -- HOST REMOTE_PYTHON $PWD/ENV/bin/python
blender --python tests/test_workspace.py -- $PWD/ENV/bin/python

# GUI scenes and screenshots (opens a window, runs the cells, saves PNGs, quits)
blender --window-geometry 0 0 1800 1100 --python tests/gui_harness.py -- \
    --scene tests/scenes/demo.py --out /tmp/demo.png --python-env $PWD/ENV/bin/python
```

`tests/scenes/demo.py` builds the example canvas (`pynodes/canvas/examples.py`) for the screenshots above, plus an ssh section when `PN_REMOTE_HOST` and `PN_REMOTE_PYTHON` are set. `tests/test_workspace.py` checks the workspace template, the welcome canvas and the example (needs a window). `tools/make_workspace.py` regenerates `pynodes/data/workspace.blend`.

Code layout:

- `pynodes/kernels/` Jupyter wire protocol over pyzmq, the in-process Blender kernel, kernel discovery and the scheduler that runs cells.
- `pynodes/canvas/` node types, layout, the draw handler that paints code and outputs inside nodes, the in-node editor, operators and UI.
- `pynodes/render/` output handling (MIME bundles), HTML rendering, video decoding.

## License

Copyright (C) 2021-2026 Charles Strauss. Released under the GNU General Public License v3.0 or later, the same license family as Blender. See [LICENSE](LICENSE).
