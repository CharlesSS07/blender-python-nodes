<h1 align="center">PyNodes Research Canvas</h1>

<p align="center">
A 2D research canvas inside Blender: Jupyter-style code cells, their outputs, images, video and notes on one zoomable surface.<br>
Cells run on a local Python, on Blender itself, on any Jupyter kernel, or on a machine you reach over ssh.
</p>

<p align="center">
<img alt="Blender 5.0+" src="https://img.shields.io/badge/Blender-5.0%2B-E87D0D?logo=blender&logoColor=white">
<img alt="Jupyter kernels" src="https://img.shields.io/badge/kernels-Jupyter-F37626?logo=jupyter&logoColor=white">
<img alt="License: GPL-3.0-or-later" src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue">
</p>

![a canvas with code, plots, renders, a reference board and a remote kernel](docs/images/overview.jpg)

The canvas is the main idea. Links between cells are optional: use them when one cell needs another cell's result, and ignore them otherwise. Requires Blender 5.0 or newer (developed on 5.3).

## What it does

**Cells that feel like JupyterLab.** Syntax-highlighted code drawn inside the node, edited in place. Outputs render below the code: text with ANSI colors, tracebacks, pandas tables, matplotlib figures, PNG/JPEG/SVG, HTML, markdown and video. `IPython.display` works, including `update_display` and `clear_output`.

**Several kernels on one canvas, color coded.** Each cell picks its kernel, and each kernel has a color: python cells are blue, Blender cells orange, remote and other kernels get their own colors. The header, the output socket and the wires carry that color, so you can see at a glance where code runs and where data crosses from one kernel to another. Values pass between kernels through links: the input socket becomes a variable in the receiving cell. When a value leaves the Blender kernel, Blender data is converted into plain arrays (images become `(H, W, 4)` float arrays, mesh objects become `verts`/`faces`/`matrix_world`).

**Blender as a kernel.** The `blender` kernel runs cells inside Blender with `bpy`, `C`, `D`, `np`, `math` and `mathutils` already imported. `render()` renders the current scene and shows the result in the cell; `render(array=True)` returns it as a float array in scene-linear values instead, for sweeps and measurements. Cells on this kernel can build scenes, set up materials and cameras, and hand results to the other kernels.

**Shell commands.** `!cmd` runs a shell command and streams its output. `files = !ls *.csv` captures output lines into a variable. `{expr}` and `$var` expand Python values into the command. `%pip`, `%cd`, `%env` and `%time` work in the Blender kernel. Regular kernels use IPython's own versions.

**Remote kernels over ssh.** Add a kernel of kind SSH with a host and a remote Python that has `ipykernel` installed. The extension forwards the kernel ports through ssh and starts the kernel remotely. The remote kernel stops when the ssh connection closes for any reason, so a crash on your side does not leave processes running on the server.

**A reference board.** Drag images and videos from Finder or Explorer onto the canvas and they pack into rows. Videos play inline (decoded with ffmpeg). An image node linked into a cell passes its file path. Notebooks (`.ipynb`), `.py` and `.md` files, data files (csv, parquet, json, npy, h5, pickle and others) and 3D files can also be dropped and turn into cells.

**Saved with the .blend file.** Code, outputs and images are stored in the .blend, so a canvas reopens with its results. Notebooks can be imported and exported.

<table>
<tr>
<td width="50%"><a href="docs/images/mesh.jpg"><img src="docs/images/mesh.jpg" alt="numpy mesh into Blender, rendered, and read back"></a><br><sub>A mesh built in numpy, rendered by the <code>blender</code> kernel and read back as an array.</sub></td>
<td width="50%"><a href="docs/images/data.jpg"><img src="docs/images/data.jpg" alt="download with curl, then pandas and matplotlib"></a><br><sub>Download with <code>!curl</code>, then pandas and matplotlib.</sub></td>
</tr>
<tr>
<td><a href="docs/images/shell.jpg"><img src="docs/images/shell.jpg" alt="ffmpeg called from a cell, the video plays inline"></a><br><sub>ffmpeg called from a cell; the video plays inline.</sub></td>
<td><a href="docs/images/remote.jpg"><img src="docs/images/remote.jpg" alt="a cell running on a GPU machine, plotted locally"></a><br><sub>A cell on a GPU machine over ssh, plotted by a local cell.</sub></td>
</tr>
<tr>
<td colspan="2"><a href="docs/images/board.jpg"><img src="docs/images/board.jpg" alt="every HDRI that ships with Blender on a board, one read by the Blender kernel and analyzed in python"></a><br><sub>The HDRIs that ship with Blender on a reference board; one is read by the <code>blender</code> kernel and analyzed in python.</sub></td>
</tr>
</table>

## Example projects

`examples/` holds four canvases built by operating Blender through its user interface, as a test of whether the tool holds up for real work. Open one with the extension installed and press Run All. [`examples/NOTES.md`](examples/NOTES.md) is the log from building them: what worked, what got in the way, and a comparison with JupyterLab for each project.

![GPT-2 small rendered from its weights: 12 layers of attention heads, coloured by copying score, with composition curves](docs/images/llm-atlas.jpg)

**[`llm_weights.blend`](examples/llm_weights.blend): GPT-2 small, read from its weights.** Copying and suppression heads come from eigenvalues of each head's OV circuit, and composition scores between heads in different layers come from the weight matrices ([Elhage et al. 2021](https://transformer-circuits.pub/2021/framework/index.html)). Together they recover the induction circuit: previous-token head L4H11 writes into induction heads L5H1, L5H5, L6H9, L7H2 and L7H10. Reading tokens through layer 0's output instead of the raw embedding also gets the name movers (L9H6, L9H9, L10H0) and negative name movers (L10H7, L11H10) of the indirect-object circuit ([Wang et al. 2022](https://arxiv.org/abs/2211.00593)) right. The analysis runs in its own kernel (`uv sync --project examples/interp`, about 1 GB). A `blender` cell turns the results into the 3D atlas above, which stays in the file as a scene you can orbit. The canvas reads left to right:

![the GPT-2 canvas in five frames: setup, embeddings, heads, circuits, atlas](docs/images/ex-llm-canvas.jpg)

<table>
<tr>
<td width="33%" valign="top"><a href="docs/images/ex-phase-curve.jpg"><img src="docs/images/ex-phase-curve.jpg" alt="phase curve canvas"></a></td>
<td width="33%" valign="top"><a href="docs/images/ex-earthquakes.jpg"><img src="docs/images/ex-earthquakes.jpg" alt="earthquake canvas"></a></td>
<td width="33%" valign="top"><a href="docs/images/ex-hdri-board.jpg"><img src="docs/images/ex-hdri-board.jpg" alt="HDRI and matcap board canvas"></a></td>
</tr>
<tr>
<td valign="top"><b><a href="examples/phase_curve.blend"><code>phase_curve.blend</code></a></b><br>The phase curve of a rendered sphere. <code>blender</code> cells render 54 views at different sun angles and surface roughness, and <code>python</code> cells measure them: at roughness 0 Cycles matches the analytic Lambert sphere (geometric albedo 0.3331 against 1/3), and rough surfaces come out with the Moon's flat full disc.</td>
<td valign="top"><b><a href="examples/earthquakes.blend"><code>earthquakes.blend</code></a></b><br>Ten years of USGS M4.5+ earthquakes (downloaded on first run): Gutenberg-Richter fits per magnitude type and Omori aftershock decay for the M8+ events.</td>
<td valign="top"><b><a href="examples/hdri_board.blend"><code>hdri_board.blend</code></a></b><br>Blender's bundled HDRIs and matcaps on an image board, with cells that measure light direction, colour temperature and how well 9 spherical-harmonic coefficients describe each one.</td>
</tr>
</table>

## Install

```
git clone https://github.com/CharlesSS07/blender-python-nodes.git
cd blender-python-nodes
tools/build.sh install
```

`tools/build.sh` downloads the pyzmq wheels, builds `dist/pynodes-<version>.zip` with `blender -c extension build`, and installs it into Blender's `user_default` repository. Set `BLENDER=/path/to/blender` if Blender is not at `/Applications/Blender.app`. You can also install the zip by hand from Edit > Preferences > Get Extensions > Install from Disk.

Then in Blender, right-click any workspace tab at the top of the window and choose **Add Research Canvas Workspace**. It opens a full-window canvas with a short welcome note. You can also switch any area to the **Research Canvas** editor (listed with the other node editors).

To see a filled-in canvas, choose **Add > Example Canvas** (or the Example Canvas button on an empty canvas). It builds the canvas in the first screenshot, minus the ssh section, and runs it. The example renders in a scene of its own called "Example", so your scenes are left alone, and it writes its downloads to the extension's cache folder.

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
uv sync                  # test env in .venv/, from pyproject.toml and uv.lock
export BLENDER_USER_RESOURCES=/tmp/pynodes-profile   # isolated Blender profile for tests
tools/build.sh install

# headless tests
blender -b --python tests/test_headless.py -- $PWD/.venv/bin/python
blender -b --python tests/test_editor.py
blender -b --python tests/test_ssh.py -- HOST REMOTE_PYTHON $PWD/.venv/bin/python
blender --python tests/test_workspace.py -- $PWD/.venv/bin/python

# GUI scenes and screenshots (opens a window, runs the cells, saves PNGs, quits)
blender --window-geometry 0 0 1800 1100 --python tests/gui_harness.py -- \
    --scene tests/scenes/demo.py --out /tmp/demo.png --python-env $PWD/.venv/bin/python
```

`tests/scenes/demo.py` builds the example canvas (`pynodes/canvas/examples.py`) for the screenshots above, plus an ssh section when `PN_REMOTE_HOST` and `PN_REMOTE_PYTHON` are set. `tests/test_workspace.py` checks the workspace template, the welcome canvas and the example (needs a window). `tools/make_workspace.py` regenerates `pynodes/data/workspace.blend`.

Code layout:

- `pynodes/kernels/` Jupyter wire protocol over pyzmq, the in-process Blender kernel, kernel discovery and the scheduler that runs cells.
- `pynodes/canvas/` node types, layout, the draw handler that paints code and outputs inside nodes, the in-node editor, operators and UI.
- `pynodes/render/` output handling (MIME bundles), HTML rendering, video decoding.

## License

Copyright (C) 2021-2026 Charles Strauss. Released under the GNU General Public License v3.0 or later, the same license family as Blender. See [LICENSE](LICENSE).
