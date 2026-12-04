# Research Canvas field notes

Driven only through `tools/ui` (real mouse/keyboard events into Blender 5.3). Screenshots referenced below live in `examples/shots/`.

## Setup

Right-click on a workspace tab > Add Research Canvas Workspace worked first try and opens a canvas with a welcome note and an empty python cell.

## Project 1: earthquakes (examples/earthquakes.blend)

USGS ComCat, all M4.5+ events 2015-2025 (81,515), downloaded with `!curl` in a loop from a cell. Cells: download, load/clean (top-10 table), depth-class world map, Gutenberg-Richter fit with bootstrap CI, magnitude-type split, Omori-Utsu aftershock fits for the eight M8+ events, plus an intro note and a findings note. Load cell's output socket renamed to `quakes` and linked into three downstream cells. Restart Kernel + Run All reproduces everything in about 2 s (data cached in `examples/eq_data/`). Overview: `shots/p1_overview.png`.

Results that came out of it: the all-events b-value is 1.16 with a kink at M6; splitting by magnitude type shows mb saturating at 6.7 (b = 1.95) and Mw giving b = 1.007 [0.98, 1.03]. Pure GR on Mw predicts 1.3 M8+ per year vs 0.73 observed. Shallow M8+ events had 150-1,600 M4.5+ aftershocks in 200 days (Omori p 0.86-0.96); the 123 km deep Peru M8.0 had 7. Kamchatka 2025 M8.8 had 186 events in its rupture area in the 200 days before.

- Workflow that worked well: hover over empty canvas, Shift+Alt+A, the new cell appears at the mouse already in edit mode, paste, Shift+Enter. Fast.
- Matplotlib figures and DataFrames render well. The DataFrame shows as a native table, readable after zooming in.
- Tracebacks render in red with the cell header turning red ("python error"), easy to spot from far out.

## Project 2: Blender kernel (examples/phase_curve.blend)

Photometric phase curve of a rendered sphere. Two orange `blender` cells build a scene "Phase" (sphere, sun at phase angle alpha, ortho camera, black world) and render 18 phase angles x 3 Oren-Nayar roughnesses with Cycles (54 renders at 128 px in 2.4 s). The render stack crosses an orange wire as `phase_renders` into blue `python` cells that do the photometry: phase function vs the analytic Lambert sphere, geometric albedo, phase integral, Bond albedo, Minnaert limb-darkening fit, and a comparison with the real Moon. Intro note on top, findings note under the scene cell. Overview: `shots/p2_overview.png`.

Results: at roughness 0 Cycles reproduces the Lambert sphere almost exactly (p = 0.3331 vs 0.3333, q = 1.496 vs 1.5, A = 0.498 vs 0.5, phase curve within 0.0002, Minnaert k = 1.001). Roughness 1 gives a Moon-like flat full disc (k = 0.455) and a quarter-phase ratio of 0.129 (Lambert 0.318, real Moon about 0.08, from the quarter Moon being about 2.7 mag fainter than full: https://asterism.org/2019/04/12/how-bright-is-the-moon/). The rough BSDF loses 5-10% of the energy (Bond albedo 0.473 and 0.452). Not checked: which Oren-Nayar variant Cycles 5.3 implements.

- This is the strongest case for the tool. Scene building, rendering and numerical analysis on one surface, with the data hand-off visible as a wire from an orange cell to a blue one. In JupyterLab I would need a separate Blender script, files on disk as the interface, and a second process to keep in sync.
- `render(scene=sc)` in a loop was fast and returns Images; converting to numpy inside the blender cell and removing the Image datablocks kept the .blend small. A `render()` option to return a numpy array directly (no Image created or packed) would suit sweeps, which are the common case.
- The `blender` kernel preloads `bpy, C, D, np, mathutils` but not `math`; my first scene cell failed on `math.radians`. Harmless, but `math` is in nearly every bpy snippet.
- `World.use_nodes` / `Material.use_nodes` print DeprecationWarnings in 5.3 into the cell output (Blender's, not the extension's). I removed those lines.
- The 2.4 s render loop blocks the whole UI while it runs (the blender kernel is Blender's main thread). Fine at this size; a 10-minute sweep would freeze the window with no progress shown.

## Project 3: reference board (examples/hdri_board.blend)

Blender's bundled lighting: the 8 world HDRIs and 27 matcaps from `datafiles/studiolights`, dropped onto the canvas with one drop each (the image nodes pack themselves into a tidy grid, HDRIs tonemapped correctly). An orange `blender` cell reads every EXR into float arrays and sends `hdri` to two blue `python` cells. Intro note top left, findings note under the HDRI analysis. Restart + Run All reproduces the board in about 7 s. Overview: `shots/p3_overview.png`.

Results:
- HDRI cell: directionality (length of the mean light vector) runs from 0.14 for studio (two opposed softboxes cancel) to 0.79 for sunrise (low sun holding 64% of the light). Contrast on a grey ball: sunrise 38x, night 30x, sunset 8.6x. Mean sky colour 4880 K (night) to 7820 K (studio), McCamy approximation. The figure shows a grey Lambert ball under each HDRI and a key-light map.
- Order-2 spherical harmonics (9 numbers, the standard real-time diffuse lighting representation; Ramamoorthi & Hanrahan 2001 report "average errors of only 1%", https://cseweb.ucsd.edu/~ravir/papers/envmap/) measured against brute-force irradiance at 400 normals: 1.3% rms for sunset, 3-4.4% for most maps, 9.4-9.6% for sunrise and studio, and over 100% relative error on the dark side of those balls. My metric (rms over random normals relative to the mean) may not match the paper's.
- Matcap cell: each matcap is fitted with 9 SH terms in the normal. The pass mark comes from true Lambert balls rendered from the 8 HDRIs at 4 headings (worst: R2 0.86, residual 21.7%, both from sunrise). 14 of 27 matcaps pass (clay, basic, resin, red_wax, ceramic_dark, check_rim_dark, brush preview, and check_normal+y trivially); metals, toon, hard-surface, pearl, reflection-stripe and ceramic_lightbulb fail.
- What the board did well: drop 35 files, get a sorted visual grid in seconds, then put numbers next to the pictures. The matcap montage in the cell sits beside the image nodes it analyses, so a surprising score can be checked by looking one node over.
- What it did not do: the image nodes do not pass anything useful to a cell for this case. An image node's output socket gives the file path; I could have linked 35 nodes, but one glob in a cell was simpler. A "selected image nodes -> list of paths" or a frame-level output would make the board itself the input.

## Project 4: GPT-2 small weight atlas (examples/llm_weights.blend)

Setup through the UI: `uv venv examples/interp-env` plus the listed packages (pandas had to be added later for tables), then N > Canvas > Kernels > + > Python, Interpreter set to `examples/interp-env/bin/python`, renamed to `interp` (Ctrl+click on the name; see bugs), and made the canvas Default so new cells use it. The kernel colour (pink) then marks every interp cell, wire and socket. Loading GPT-2 takes 36 s once; every later cell reuses the in-memory weights.

Cells, in run order: intro note; load (split weights per head, fold LayerNorm scales); position embeddings (PCA, cycles, cosine matrix, norms); token embeddings (8 word groups, number line); OV circuits (copying score from eigenvalues of the token-to-token map, checked by a self-map test on 2000 common words, colour bars on both heatmaps); composition (Q/K/V composition 144x144 from weights minus a random-matrix baseline, plus one forward pass on repeated random tokens for previous-token and induction scores); evidence table for every named head; findings note; and an orange blender cell that receives `atlas` (copying, induction, previous-token scores, top 54 composition edges) and `pos_curve` (1024 x 3) over two wires, builds the scene "Atlas" and renders it. Restart + Run All reproduces the whole canvas in under 3 minutes (after the reordering described under Bugs), and the re-rendered atlas looks identical to the first one. README image: `shots/p4_atlas.png` (1920x1200, EEVEE, ortho camera that frames itself to the content, legend and labels parented to the camera). Canvas: `shots/p4_overview.png`. The scene stays in the .blend: switch the scene to Atlas in any 3D view and orbit (`shots/p4_viewport.png`).

Results (heads named LxHy):
- Induction circuit from weights: L4H11 (previous-token score 0.99) is the rank-1 K-composition writer, out of all earlier heads, into each of the five strongest induction heads L5H5 (0.93), L7H10 (0.92), L6H9 (0.91), L5H1 (0.90), L7H2 (0.84), at 0.086-0.102 above the random baseline. Into the copying heads L9H3 and L10H9 it ranks 132nd and 112th. This is the previous-token + induction head mechanism from Elhage et al. 2021 (https://transformer-circuits.pub/2021/framework/index.html), found here with one forward pass only to label the heads.
- Copying heads: L9H3, L10H9, L8H7, L11H3, L11H11 (copying score 0.99-1.00; the head's output for a word is that word itself for 69-87% of 2000 common words; L10H9 maps John -> John, Paris -> Paris). 84 of 144 heads score above 0.5; corr(copying score, self-map rate) = 0.72.
- Suppression heads: L1H11, L4H7, L5H11, L6H6 (copying score -1.00; the attended word is the most suppressed output for 92-99% of words).
- Position embeddings: top 3 principal components hold 91% of the variance and trace a helix; position 0 is an outlier (length 9.9 vs median 3.37). Numbers: neighbouring numbers have cosine 0.81, numbers more than 20 apart 0.53.
- The miss, checked against a published circuit: the IOI paper (Wang et al. 2022, https://arxiv.org/abs/2211.00593, Sec. 3.1) names L9H6, L9H9, L10H0 as name movers and L10H7, L11H10 as negative name movers. Here L10H0 copies (0.97), L9H6 weakly (0.59), L9H9 barely (0.26), and the two negative heads come out -0.11 and +0.99. Reading heads through the raw token embedding is the cause; late heads see tokens after MLP0 and earlier layers. The colours in the atlas are reliable for early heads and a first guess for layers 9-11. The fix to try next is an effective embedding including MLP0.

- What the canvas did well: one model load shared by five analysis cells; two pink wires into one orange cell turn numpy results into a lit, labelled 3D scene with no export step, and re-running that cell after a change in the analysis rebuilds the scene. The README image is a product of Run All, not a separate script. Iterating on the render (camera, lights, legend) in the same document as the numbers was quick: edit, Shift+Enter, look at the saved PNG.
- What it did not do: about 80% of the work was ordinary notebook analysis, and for that the canvas was slower than JupyterLab (wide tables clipped until the node is resized, the 3-minute load-then-analyse loop gave no progress, and cells placed by eye run in an order nobody chose; see the Run All bug).

## Bugs

- Multilayer EXRs (Blender's own matcaps, which store `diffuse.*` and `specular.*` passes) show as image nodes with "0x0" in the header and a stretched preview of one layer; check_gradient and metal_bronze show solid black. 26 of 27 matcaps are affected (check_normal+y is a plain EXR and shows 512x512). `bpy.data.images.load` on these files also reports size (0, 0) and no pixels, so the node probably reads `Image.size`; the preview should come from a render layer/pass (ImageUser) or the composite of passes. Workaround in the cell: Blender's bundled `OpenImageIO` reads them fine. Screenshot `shots/p3_bug_matcap_0x0_stretched.png`.
- Markdown notes drop intraword underscores: `red_wax, ceramic_dark, check_rim_dark` rendered as "redwax, ceramicdark, checkrimdark" while `ceramic_lightbulb` in the same paragraph rendered correctly. CommonMark does not treat intraword `_` as emphasis. Workaround: backticks. Screenshot `shots/p3_bug_markdown_underscores.png`.
- Renaming an output socket does not make the cell stale. I ran the sweep cell (socket `out`, last expression a `print`, so value None), then renamed the socket to `phase_renders` in the sidebar, linked it, and ran the downstream python cell. It received `phase_renders = None` and failed with `TypeError: 'NoneType' object is not subscriptable`. Expected: the rename marks the cell stale so the downstream run re-runs it, or at least a warning that the linked value is None because the variable did not exist when the cell ran. Re-running the upstream cell by hand fixed it. Screenshot `shots/p2_bug_none_after_rename.png`.
- Kernel picker in the cell row: clicking an entry ("blender") in the dropdown list did not change the kernel (tried twice); the cell kept running on python. Typing `blender` into the field and pressing Enter worked. This may be the `tools/ui` click (a press without a prior hover move) rather than the extension, but Blender's own menus accepted such clicks elsewhere in this session (Add menu, editor-type menu).
- Run All ignores dependencies that go through the shared namespace and orders cells by canvas position, with linked dependencies pulled forward. On the GPT-2 canvas it failed twice after a restart: first the position cell (higher on the canvas) ran before the load cell that defines `W_pos`; after I moved the load cell up, the atlas cell (high on the right) pulled its linked dependency, the composition cell, ahead of the OV cell that defines `copy`. Each time Run All stopped at a NameError. I fixed it by moving cells until the reading order matched the execution order. Since the canvas already records each cell's last execution count, Run All could replay the previous session's order, or at least warn when a cell reads a name that a later cell defines (`runtime.assigned_names` already finds definitions).
- Same socket-rename bug as project 2, new symptom: after renaming the composition cell's output to `atlas` and linking it to a blender cell, the blender cell failed with `NameError: name 'atlas' is not defined` (the variable existed in the interp kernel, but the cell was not re-run after the rename, so nothing was exported). Re-running the upstream cells fixed it. Screenshot `shots/p4_bug_rename_nameerror.png`.
- Kernel list in the sidebar: double-clicking a kernel's name to rename it did not open the text field; the typed name ("interp") went into the selected welcome note instead and replaced its text. Ctrl+click renamed it. Blender UI lists normally rename on double-click, so this is either the list's template or the same tools/ui double-click limitation noted in CLAUDE.md.
- tools/ui harness (not the extension): File > Save As opens Blender's file browser in a new OS window by default, and `tools/ui` only screenshots and sends events to `windows[0]`, so the dialog is invisible and unreachable. Workaround through the UI: switch the canvas area to the Preferences editor, Interface > Editors > Temporary Editors, set File Browser and Preferences to "Maximized Area" and Render In to "Keep User Interface", then switch the area back to Research Canvas. Two orphan file browser windows from the first attempts may still be open off-screen.

## Friction

- The python kernel's working directory is `$HOME` while the .blend is unsaved. My first download cell wrote `~/data/` (11 CSVs) into the home folder. After Save As the running kernel stays in `$HOME`; only a kernel restart moves it to the .blend's folder. JupyterLab always starts in the notebook's folder. Suggest: start kernels in a temp/project folder for unsaved files and restart (or `os.chdir`) on first save, or at least show the cwd in the kernel row.
- After Restart Kernel, every cell shows "edited, not run" although nothing was edited. "stale (kernel restarted)" would be accurate.
- New cells always default to the `python` kernel, even when created with Shift+Alt+A next to a selected `blender` cell. Every blender cell needs the kernel changed by hand. Inheriting the active cell's kernel would match how people work in runs of same-kernel cells. Found in project 4: the canvas Default kernel field (sidebar, Canvas tab) changes this default, which solves it for a canvas that is mostly one kernel; it is easy to miss.
- The sidebar Kernel field is blank for cells on the default kernel; blank means "default (python)", which I only worked out by comparing two cells.
- Node resize: works by dragging the right border, but the grab zone is 1-2 screen pixels when zoomed out; about half my attempts moved the node, started a box select, or did nothing. One miss left a modal selection gesture running until Esc. A visible resize grip would help.
- Wide output (a 7-column DataFrame, long code lines) is clipped at the node's right edge with no horizontal scroll and no ellipsis. I noticed a missing column only by reading the code. Code lines do not wrap. Widening the node is the only fix.
- Output sockets sit at the top-right and the `+ input` socket at the bottom-left of every cell, so a link from cell A to cell B below it runs from A's top-right corner back across A's body. On the reference board the `hdri` wire to the matcap cell crosses the whole HDRI analysis cell. An input socket at the top-left would give short wires for the normal top-to-bottom layout.
- Mouse-wheel zoom does not zoom toward the cursor (Blender default), so every zoom on a big canvas needs a pan afterwards. View Selected (numpad .) on a clicked node was the reliable way to get close.
- At overview zoom, note text is not drawn at all (blank boxes with a title) while code cells still draw a minimap of their code. The notes carry the story, so the overview is the one view where they matter most. Drawing them as greeked lines, or keeping the heading large, would help.
- Notes do not reflow neighbours: a longer note grows downward over the cell below it.
- A new Markdown Cell from the Add menu is created at the menu's position (top-left of the screen), not where the mouse was or in the view centre, so it lands in empty space and has to be dragged back.
- Moving a node by its header works, but the header strip is thin when zoomed out; grabbing the code area instead starts a box select or edit. Box select on empty canvas also picked up a large cell whose top edge was inside the box, so a group move dragged an unrelated cell along.
- Header buttons moved after the extension update (Restart Kernel is now the circular arrow next to Run All; the old spot opens "Add Files to Canvas"). Fine, but the Restart button restarts only the canvas default kernel, which the tooltip says; a "restart all" for multi-kernel canvases would make reproducibility checks one click.
- HF/transformers progress bars and warnings land in the load cell's output as red stderr text, which makes a successful cell look like a failure from far out. Rendering stderr in a dimmer colour than tracebacks would separate the two.
- The 3-minute Run All shows no progress beyond each cell's own running state; at overview zoom it is hard to tell which cell is running.
- The interp env needed pandas for DataFrame output; not the extension's fault, but the brief's package list will hit this.
- Moving a node by dragging its header sometimes only selected it (two attempts); G then a click always worked.
- No find/replace inside a cell; I re-pasted whole cells to change one line.

## Better than a notebook

- The cell title is taken from the first comment line, so a canvas of cells reads like a table of contents at low zoom without extra work.
- `!curl ... {y}` inside a Python for-loop just worked, same as IPython.
- Laying the analysis out as rows (data, sizes, aftershocks) with the findings note next to the last figure reads better than a 30-screen notebook scroll: at overview zoom the whole argument is visible and every figure sits next to the code that made it.
- Links document the data flow at no cost, and Run All after a kernel restart respected them in all four projects (project 4's failures came from namespace dependencies, not links).
- Two kernels in one document, with the Blender one able to build scenes, render and read any format Blender reads (EXR multilayer via its bundled OpenImageIO), and the plain python one doing numpy/matplotlib. The hand-off is one named wire.
- Dropping 35 EXRs gives a correctly tonemapped visual grid immediately; a notebook would need code just to look at them.
- The GPT-2 canvas: analysis in one kernel (torch, sklearn) and a 3D scene in another, joined by two wires, with the 3D result both rendered on the canvas and kept as an orbitable scene in the same file. In a notebook the 3D part would be an exported .npz, a separate Blender script and a manual render.

## Verdict

Project 1 (earthquakes, pure data analysis): a JupyterLab notebook would have done the same job with less friction. The canvas layout and the visible links make the finished piece easier to read at a glance, but every step of the work (editing, widening cells to see tables, resizing, panning without zoom-to-cursor) was slower than in a notebook, and the `$HOME` working directory cost a misplaced download. For data-only work it is a more complicated JupyterLab with a nicer final view.

Project 2 (Blender kernel, phase curve): this is where the tool earns its place. Building a scene, rendering 54 images and doing real photometry on them in one document, with the Blender-to-numpy hand-off as a wire, is something JupyterLab cannot do and Blender's text editor cannot show. The result is a real check of Cycles (exact Lambert, 5-10% energy loss for rough Oren-Nayar) that I would not have bothered to set up as two scripts and files. The rename-socket bug and the python-default kernel cost time, but the workflow is genuinely better than the alternatives.

Project 3 (reference board): useful, with a caveat. Seeing all 35 lighting assets at once next to the numbers about them is better than a notebook, and the blender kernel again mattered because it reads EXRs (including multilayer ones through OpenImageIO) with no extra installs. But the image nodes were only a visual layer: the analysis read the files itself, Blender's own matcaps display as 0x0 stretched previews, and the notes vanish at the overview zoom where a board is looked at. Worth using for visual comparison tasks; the board itself needs to become an input to cells to be more than a pinboard beside the code.

Project 4 (GPT-2 weight atlas): the showpiece works, and it is the kind of result the tool is for. The atlas image is built from live analysis output, reproduces from Restart + Run All, and the scene can be orbited in the same .blend; no notebook gets there without a second program. The findings are real and specific (L4H11 -> L5H5/L5H1/L6H9/L7H10/L7H2 induction circuit from weights alone, copying and suppression heads with direct evidence) and include an honest miss against the IOI paper. But most of the effort was notebook-shaped analysis where the canvas added cost: Run All's position-based order broke the reproducibility check twice, the rename bug cost a run, and every table needed the node resized. For a researcher, the canvas is worth it when the deliverable is visual or spatial, and the analysis would be faster in JupyterLab with the canvas used for the last mile.

Overall: the extension is not just a more complicated JupyterLab when the work involves Blender (rendering, scenes, Blender-readable media, 3D views of analysis results). For plain data analysis it is, and the editing friction (resize, zoom, sockets, kernel defaults) is what would push people back to a notebook. Highest-value fixes, from the four projects: Run All order for namespace dependencies, socket rename marking cells stale, input sockets at the top-left, zoom-to-cursor, and visible notes at overview zoom. Fixes reported in progress during the session (cwd follows first save, restart label, tools/ui following the newest window) were not re-tested here, because Blender was not relaunched.

## Status after this round

Fixed in the extension after these notes, each with a test in `tests/test_headless.py` where it can run headless:

- Run All and single-cell runs follow names that cells read from each other in the shared namespace, not just links and canvas position. A cell that reads `W_pos` runs after the cell that defines it, wherever that cell sits, and running one cell pulls in stale definers. Restart + Run All on `llm_weights.blend` now works with the cells where the tester left them.
- Renaming an output socket marks the cell "output renamed, not run", so the next downstream run re-runs it.
- Kernels started before the first save move to the .blend's folder when it is saved.
- After a restart, cells read "from an earlier kernel session" instead of "edited, not run".
- The kernel picker in the cell row is a dropdown menu; the old search popup put its entries far from the field.
- New cells take the kernel of the selected cell, or of the nearest code cell above them.
- Cells added from the Add menu or the header buttons land in the middle of the view.
- Multilayer EXRs (Blender's matcaps) show their combined image at the right size. Dropped images are packed into the .blend, so a board opens on another machine.
- Markdown keeps underscores inside words. Zoomed-out notes keep their headings and draw body text as bars.
- The blender kernel preloads `math`; `render(array=True)` returns a float array without creating an Image.
- The header shows "Running 3/7" during a run; stderr output has a muted background, distinct from errors; the header Restart button says it restarts every kernel.
- tools/ui: follows new windows (file browser, Preferences), and no longer fires the canvas double-click from the sidebar. Renaming in a UI list still needs Ctrl+click under tools/ui, because simulated events cannot produce Blender's double-click.

Still open: input sockets sit at the bottom-left of a cell (Blender draws custom node inputs after the body), zoom to the mouse position is a Blender preference (Preferences > Navigation > Zoom to Mouse Position), node resizing needs a better grip, wide tables clip at the node edge, and notes do not push the cells below them down.

## Re-test after the fixes (round 2)

Relaunched with `tools/ui launch examples/llm_weights.blend`; the interp kernel runs from `examples/interp/.venv`. Every check below was done through the UI.

Confirmed fixed:
- Header Restart: the tooltip says it restarts every kernel of the canvas, and all three kernel dots go out after a click.
- Namespace order in Run All: the effective-embedding cell defines `copy_best`, and the composition cell reads it. With the definer placed below and later to the right of the reader, Restart + Run All ran it first ([4] eff, then [5] comp). After the story re-layout (eff left of comp, inside frames), Restart + Run All again finished with every cell green and re-rendered the atlas.
- "Running 5/8" shows in the header during a run.
- New cells take the selected cell's kernel: Shift+Alt+A with the blender atlas cell selected gave a blender cell. Cells added from the Add menu land in the middle of the view.
- The kernel field in the cell row and in the sidebar is a dropdown.
- Socket rename: renaming a run cell's output from `out` to `a` shows "[2] output renamed, not run".
- The blender kernel has `math` preloaded, and `render(scene=..., resolution=(96, 60), samples=1, array=True)` returns a (60, 96, 4) float32 array in 0.2 s.
- stderr (the tqdm warning in the load cell) has its own muted background, distinct from stdout and from errors.
- Markdown keeps intraword underscores (`copy_best`, `W_E`, `self_top1`). Zoomed-out notes show headings and bars.

Not re-tested in this session: kernel cwd following the first save (needs a new unsaved file), multilayer EXR matcaps and image packing (hdri_board.blend), tools/ui following the Save As window, the sidebar double-click fix, and Ctrl+click rename in UI lists.

New problems found this round:
- Bug (data flow, silent): moving a node with G across a wire auto-inserts it into that link (Blender's node insert-on-link). That happened three times during the re-layout. The comp -> atlas link became comp -> evidence and evidence -> atlas, and pos -> atlas became pos -> OV -> eff -> atlas. Each inserted cell grew a new input socket (`atlas`, `pos_curve`, `Cell_004`). The atlas cell then failed with `NameError: name 'atlas' is not defined`, even though its input socket still showed a wire. The NameError for a linked input is the bad part: nothing says the link now comes from a different cell. The transfer should have brought over the evidence cell's DataFrame; why the value was dropped instead is not yet known. Fix: disable insert-on-link for canvas nodes (or for cells only), and report "input 'atlas' gets no value from <cell>" instead of a NameError. The stray unlinked inputs are still on the OV, eff and evidence cells.
- The blender kernel has no IPython, so `IPython.display.Image(..., width=)` fails with ModuleNotFoundError. The kernel's own `Image` takes no width. An image output on the canvas is capped at its pixel width in node units, so widening the node does not enlarge a 1920 px render. Workaround in the atlas cell: show an upscaled copy (`img.copy().scale(3840, 2400)`). A `width=` on `Image` / display metadata would fix it.
- "Max Output Lines" has no effect on images. Setting it to 400 made no difference; the field could say it only applies to text.
- Ctrl+J is "Join Nodes" in Blender 5 and fails with "Selected nodes can't be joined". "Join in New Frame" is only in the Node menu, with no shortcut.
- The sidebar again opened as a bare tab strip twice after N; clicking the Node tab opened it.
- Markdown wrap: a long first paragraph in the heads note cut "itself" to "itse" at the right edge (the next line starts with "then"), so a word was clipped instead of wrapped.

## Project 4, round 2: the IOI miss, fixed with an effective embedding

What changed: a head in layer 1 or later never reads raw W_E. It reads the residual after block 0. The new cell builds, for every token, x = W_E + mean(W_pos[1:128]); adds the attention-0 output for the token attending to itself (c_proj of the value of ln_1(x)); adds MLP0 of the result; normalises each row as LayerNorm would (no gain, since gains are folded into W_V); and centres over the vocabulary. It then recomputes the OV copying score (sum of eigenvalues / sum of their absolute values, Elhage et al. 2021) and the self-map rates on 2000 common words. Layer 0 keeps raw W_E, since it really reads it.

Result: the IOI heads now come out right. Name movers L9H6, L9H9, L10H0 go from 0.59, 0.26, 0.97 (W_E) to 1.00, 0.99, 1.00. Negative name movers L10H7, L11H10 go from -0.11, +0.99 to -1.00, -0.99, matching Wang et al. 2022 (arxiv.org/abs/2211.00593, Sec. 3.1). Either block-0 path alone is enough: W_E plus attention-0 gives 0.98, 0.98, 0.99, -0.99, -0.94, and MLP0's output alone gives 0.99, 0.99, 1.00, -0.99, -0.99. So "MLP0 is the effective embedding" is not the whole story here: the attention-0 self path flips the signs too.

Side effects, reported honestly: 20 of 144 heads change copying score by more than 0.5 (82 heads above 0.5, 19 below -0.5 with the effective embedding). Some first-round labels did not survive. L9H3 and L10H9 were the top self-map copiers through W_E (0.87, 0.80) and drop to 0.41 and 0.01. L4H7 was the strongest suppressor (bottom-1 0.99) and drops to 0.03 (its copy score stays -0.82). L1H11 drops to 0.22. Self top-1 with the effective embedding: L7H2 0.89, L6H9 0.74, L7H10 0.74, L8H1 0.71, L7H1 0.62, L9H9 0.62, so the induction heads are the clearest copiers. Self bottom-1: L8H10 0.72, L10H7 0.68, L11H10 0.57, L5H11 0.49. L8H10 is one of the IOI paper's S-inhibition heads.

Updated on the canvas: the findings note rewritten with these numbers and a "corrected from the first version" paragraph; a new note under the effective-embedding cell with the before/after; the intro note mentions the effective embedding; the evidence table has W_E and effective columns. The atlas colours tiles by the effective-embedding score, drops the "L4H7 suppresses" callout, and says in the subtitle that tokens are read through layer 0's output. shots/p4_atlas.png is replaced.

Caveat: the effective embedding assumes a token attending only to itself at an average position, which is the usual approximation but not what happens mid-sentence.

## Story layout

The canvas now reads left to right in five frames, each with a 64 px label legible at overview zoom: 1 Setup (intro note, load cell), 2 Embeddings (positions, tokens), 3 Heads: what each one writes (OV cell, effective-embedding cell, and the note explaining the change under them), 4 Circuits: who reads whom (composition, evidence table, findings note), 5 Atlas (the render, shown at 3840 px so it fills most of the overview). Restart + Run All works in this layout (see above). shots/p4_overview.png is replaced.

Layout friction: moving nodes with G, then a click, works well; frames come from Node > Join in New Frame, then F2 to rename and Label Size in the sidebar. The insert-on-link bug above is the one real trap: after any re-layout, check that every wire still goes where it did.

## Fixed after round 2

- Insert-on-link: dragging a cell across a wire no longer splices it in. The canvas restores the original wire, drops the input the dragged cell would have gained, and moves cells pushed by auto-offset back. Checked with G-drag through tools/ui, and with a test in tests/test_headless.py.
- A linked input whose link is invalid (a loop between cells) or muted now stops the cell with "Input 'x' gets no value: its link from 'Cell' is invalid..." instead of a NameError inside the code.
- The Max Output Lines tooltip says it applies to text only.

Still open from round 2: no `width=` for images shown from the blender kernel, Ctrl+J is Blender's Join Nodes (Join in New Frame has no shortcut), the sidebar sometimes opens as a bare tab strip, and one markdown line clipped a word at the right edge. The stray unlinked inputs on the OV, eff and evidence cells in llm_weights.blend are harmless and were left as the tester saved them.
