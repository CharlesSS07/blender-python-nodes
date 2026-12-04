# Brief: use the Research Canvas like a researcher, through its UI only

This repo is a Blender extension that turns the node editor into a 2D research canvas: Jupyter-style code cells, outputs (text, plots, images, video, HTML), several kernels (a local `python`, `blender` itself with bpy, ssh), an image board, optional links that pass values between cells. Read README.md first.

The question to answer: is this actually useful for research work, or just a more complicated JupyterLab? Answer it by doing real work in it.

## How you operate Blender

Only through `tools/ui` (run `tools/ui help`). It starts a Blender with the extension and drives it with real mouse and keyboard events; you see it through screenshots.

- `tools/ui launch [file.blend]`, then `tools/ui shot` and Read the PNG. Every coordinate you pass is a pixel in the last screenshot.
- `tools/ui zoom X Y W H` gives a full-resolution crop: use it to read code, tracebacks, small text. Screenshots cost tokens: zoom where you need detail instead of taking many full shots.
- `click`, `click ... double`, `click ... right`, `drag` (middle-button drag pans the canvas), `scroll` (zoom), `key` (e.g. `shift+enter`, `esc`, `mod+s`, `shift+alt+a`, `n`), `type`, `paste` (for longer code, like pasting from your editor), `drop X Y FILES...` (drag files from Finder onto the window).
- Keys you type go to whatever has focus. In the node editor outside of a cell, letters are Blender hotkeys (x deletes, g grabs). Check that a cell is in edit mode before typing.
- After `tools/ui launch` without a file you get Blender's default startup. Add the canvas like a new user would: the README says how. To continue work later, launch with the saved .blend.
- Never script Blender from outside (no `blender --python`, no bpy, no editing the .blend any other way, no tests/gui_harness.py). You may use the shell for what a researcher does outside the app: download a dataset, look at files, check a log. The work itself happens on the canvas.
- Do not edit files under `pynodes/` or `tools/`. When something is broken or awkward, write it down (below) and work around it the way a user would. If a bug blocks you completely, write it down, stop that project, and move on.
- The Blender log is at /tmp/pn-ui-blender.log.

## What to build

Three example projects, each saved as `examples/<name>.blend` (Save As through the File menu; save often). Make each one something a researcher would be glad to open: real data or real computation, results that say something, short notes on the canvas explaining what and why. Use the canvas layout to tell the story: groups of cells, notes, images beside the analysis. Not toy `print(1+1)` cells.

1. **Data analysis on a real public dataset** you download (for example USGS earthquake catalog, NOAA climate series, Our World in Data, a UCI dataset). pandas, matplotlib, some modelling or statistics. Show tables and figures.
2. **A project where Blender as a kernel matters**, the thing JupyterLab cannot do. For example: generate a synthetic image dataset by rendering a procedurally varied scene in the `blender` kernel, pass the renders to the `python` kernel, and analyze or fit something on them; or simulate something physical, build it as geometry in Blender, render it, and measure it back. Link cells across kernels.
3. **A reference board plus analysis**: drop a set of images or videos (Blender ships HDRIs under /Applications/Blender.app/Contents/Resources/5.3/datafiles/studiolights, or download a public image set), arrange them, and run analysis on them in cells (color statistics, clustering, feature extraction, whatever is interesting).

Use `!` shell commands in cells where natural (curl, ls, ffmpeg). The remote ssh kernel is out of scope.

## What to write down

Keep `examples/NOTES.md` as you go, one line per paragraph:

- Every bug: what you did, what you expected, what happened, screenshot path (keep the useful screenshots in `examples/shots/`).
- Every friction point: things that took several tries, things you had to guess, things JupyterLab does better, things that are hard to discover.
- Things that worked better than a notebook would.
- At the end: an honest verdict per project. Would a researcher use this over JupyterLab, for what, and what would have to change.

Don't commit or push. When all three projects are saved and NOTES.md is complete, `tools/ui quit` and say you are done, with a short summary.

## Project 4 (added): a weight atlas for a small LLM

A toy mechanistic-interpretability tool, saved as `examples/llm_weights.blend`: make GPT-2 small's weights readable by a person, using only the weights (no training, little or no inference). It's a playful example, not a paper, but the methods should be real ones.

Setup like a researcher would: in the shell, make a separate env for it (`uv venv examples/interp-env` and `uv pip install --python examples/interp-env/bin/python ipykernel torch transformers numpy matplotlib scikit-learn`; about 1.5 GB with the model, there are ~17 GB free). Then add it as a kernel in the canvas sidebar (N > Kernels) and use it for the model cells. Getting that kernel set up through the UI is part of the test.

Ideas, pick what turns out interesting:
- Embedding geometry: PCA of the positional embeddings `W_pos` (GPT-2's are known to trace a smooth helix-like curve) and of token embeddings `W_E` (clusters of digits, months, names).
- Per-head QK and OV circuits from weights (Elhage et al. 2021, "A Mathematical Framework for Transformer Circuits"): `W_QK = W_Q W_K^T`, `W_OV = W_V W_O`. Take the SVD of each head's OV and project the top singular directions through `W_E` / `W_U` to read them as token lists ("this head moves names", "this head copies"). A copying score per head from the eigenvalues of `W_U^T W_OV^T W_E^T` (fraction of positive real part) finds copying heads from weights alone.
- Composition scores between heads in different layers (Q-, K-, V-composition, same paper): a 144x144 head-to-head graph from weights only, which is where induction-head pairs show up.
- The Blender part, which is the reason to do this here and not in JupyterLab: build a 3D atlas in the `blender` kernel. 12 stacked layer planes with 12 head tiles each, tile height or color by copying score, curves between heads with thickness by composition score, the positional-embedding curve as a 3D tube. Pass the arrays from the interp kernel to the blender kernel through links, render it, and show the render on the canvas next to the 2D plots. Leave the scene in the .blend so it can be orbited in the viewport.
- Notes that explain to a non-specialist what each view shows and what to look for.

Background: https://transformer-circuits.pub/2021/framework/index.html, https://arxiv.org/abs/2406.09519 (SVD of QK/OV across layers), https://bbycroft.net/llm (a 3D GPT walkthrough, for inspiration only).
