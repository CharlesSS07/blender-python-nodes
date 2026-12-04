"""Rasterize HTML outputs (pandas tables, plotly, svg, rich reprs) with a headless Chromium-family browser."""

import concurrent.futures
import os
import re
import shutil
import subprocess
import tempfile
import uuid

from . import cache

_pool = None
_browser = None

CSS = """
html, body { margin: 0; padding: 0; background: #1b1d22; color: #d7dae0;
  font: 13px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Helvetica, Arial, sans-serif; }
#pn-root { display: inline-block; min-width: 100%; box-sizing: border-box; padding: 6px 4px; }
table { border-collapse: collapse; font-variant-numeric: tabular-nums; font-size: 12px; }
th, td { padding: 4px 10px; text-align: right; border: none; white-space: nowrap; }
thead th { border-bottom: 1px solid #4a4f59; color: #e8eaed; font-weight: 600; }
tbody tr:nth-child(odd) { background: #22252b; }
tbody tr:hover { background: #2c313a; }
tbody th { color: #aab0bb; font-weight: 600; }
a { color: #61afef; }
code, pre { font-family: "DejaVu Sans Mono", Menlo, monospace; font-size: 12px; }
pre { background: #22252b; padding: 8px; border-radius: 4px; }
img { max-width: 100%; }
.dataframe caption { color: #aab0bb; }
"""

SCRIPT = """
<script>
function __pnh() { var r = document.getElementById('pn-root');
  var h = Math.ceil(Math.max(r.getBoundingClientRect().height, r.scrollHeight));
  var w = Math.ceil(Math.max(r.getBoundingClientRect().width, r.scrollWidth));
  document.title = 'PNH:' + h + ':' + w; }
window.addEventListener('load', function(){ setTimeout(__pnh, 50); });
</script>
"""


def browser():
    global _browser
    if _browser is None:
        from .. import prefs
        from ..kernels import environment

        _browser = environment.find_browser(prefs.get().browser)
    return _browser


def reset():
    global _browser
    _browser = None


def available():
    return bool(browser())


def _doc(html):
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>pn</title><style>{CSS}</style>{SCRIPT}"
            f"</head><body><div id='pn-root'>{html}</div></body></html>")


def standalone(html):
    """A full page for viewing an output in a normal browser."""
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>output</title><style>{CSS}"
            f"body{{padding:16px}}</style></head><body><div id='pn-root'>{html}</div></body></html>")


def _run(args, timeout=45):
    return subprocess.run(args, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)


def render_png(html, width_css, browser_path, scale=2):
    """Blocking. Returns path to a PNG cropped to the content height."""
    work = tempfile.mkdtemp(prefix="pynodes-html-")
    try:
        page = os.path.join(work, "page.html")
        with open(page, "w", encoding="utf8") as f:
            f.write(_doc(html))
        url = "file://" + page
        base = [browser_path, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                "--no-default-browser-check", "--disable-extensions", "--disable-sync",
                "--disable-background-networking", "--disable-component-update", "--mute-audio",
                f"--user-data-dir={os.path.join(work, 'profile')}", "--virtual-time-budget=6000",
                "--run-all-compositor-stages-before-draw"]
        r = _run(base + [f"--window-size={width_css},800", "--dump-dom", url])
        m = re.search(r"PNH:(\d+):(\d+)", r.stdout.decode("utf8", "replace"))
        height = int(m.group(1)) if m else 600
        height = max(16, min(height, 12000))
        width_css = max(width_css, min(int(m.group(2)) if m else 0, 3000))
        out = cache.path_for(f"html-{uuid.uuid4().hex[:10]}.png")
        r = _run(base + [f"--window-size={width_css},{height}", f"--force-device-scale-factor={scale}",
                         f"--screenshot={out}", url])
        if not os.path.exists(out):
            raise RuntimeError(r.stderr.decode("utf8", "replace")[-800:])
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def submit(oid, tree_name, uid, html, width_css):
    global _pool
    from ..kernels import runtime

    if _pool is None:
        _pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="pynodes-html")
    cache.cache_dir()  # resolve on the main thread
    b = browser()

    def job():
        try:
            path = render_png(html, max(200, width_css), b)
            runtime.EVENTS.put(("__render__", ("html", oid, tree_name, uid, path, None)))
        except Exception as e:
            runtime.EVENTS.put(("__render__", ("html", oid, tree_name, uid, None, str(e))))

    _pool.submit(job)
    runtime.ensure_pump()


def shutdown():
    global _pool
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None
