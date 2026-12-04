"""Drive Blender like a person: a local socket server that injects mouse/keyboard events and takes screenshots.

Started by `tools/ui launch` (Blender runs with --enable-event-simulate, so real input is ignored while it runs).
Every input goes through Blender's own event queue (Window.event_simulate), so keymaps, menus, modal
operators and the in-node editor see exactly what a mouse and keyboard would produce.

Protocol: one JSON object per connection on 127.0.0.1:$PN_UI_PORT, answered with one JSON object.
Coordinates are pixels in the last screenshot (origin top-left).
"""

import json
import os
import socket
import sys
import time

import bpy

PORT = int(os.environ.get("PN_UI_PORT", "8765"))
SHOT_MAX_W = int(os.environ.get("PN_UI_SHOT_WIDTH", "1600"))
MAC = sys.platform == "darwin"

_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
_srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
_srv.bind(("127.0.0.1", PORT))
_srv.listen(8)
_srv.setblocking(False)

# scale: window pixels per screenshot pixel; h: window height in pixels (events use pixels, not points)
STATE = {"scale": 1.0, "h": 0, "queue": [], "job": None, "wake": 0.0}

KEYS = {
    "enter": "RET", "return": "RET", "esc": "ESC", "escape": "ESC", "tab": "TAB", "space": "SPACE",
    "backspace": "BACK_SPACE", "delete": "DEL", "del": "DEL", "up": "UP_ARROW", "down": "DOWN_ARROW",
    "left": "LEFT_ARROW", "right": "RIGHT_ARROW", "home": "HOME", "end": "END", "pageup": "PAGE_UP",
    "pagedown": "PAGE_DOWN", "minus": "MINUS", "equal": "EQUAL", "slash": "SLASH", "comma": "COMMA",
    "period": "PERIOD", "f2": "F2", "f3": "F3", "f4": "F4", "f5": "F5", "f12": "F12",
}
DIGITS = ["ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE"]
PUNCT = {"-": "MINUS", "=": "EQUAL", ",": "COMMA", ".": "PERIOD", "/": "SLASH", "\\": "BACK_SLASH",
         ";": "SEMI_COLON", "'": "QUOTE", "`": "ACCENT_GRAVE", "[": "LEFT_BRACKET", "]": "RIGHT_BRACKET", " ": "SPACE"}
SHIFTED = {"_": "-", "+": "=", "<": ",", ">": ".", "?": "/", "|": "\\", ":": ";", '"': "'", "~": "`",
           "{": "[", "}": "]", "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7",
           "*": "8", "(": "9", ")": "0"}
BUTTONS = {"left": "LEFTMOUSE", "right": "RIGHTMOUSE", "middle": "MIDDLEMOUSE"}


def win():
    """The newest window: dialogs such as the file browser and Preferences open their own window on top."""
    ws = bpy.context.window_manager.windows
    w = ws[len(ws) - 1]
    if STATE.get("win") != w.as_pointer():
        STATE["win"], STATE["h"] = w.as_pointer(), 0  # a new window needs a fresh screenshot for coordinates
    return w


def to_win(x, y):
    """Screenshot pixels (top-left origin) -> window event coordinates (bottom-left origin)."""
    win()
    if not STATE["h"]:
        raise ValueError("take a screenshot first (tools/ui shot): coordinates are its pixels, and a new window (dialog, file browser) may have opened")
    s = STATE["scale"]
    return int(round(x * s)), int(round(STATE["h"] - y * s))


def ev(type_, value, x=None, y=None, unicode=None, mods=()):
    w = win()
    if x is None:
        x, y = STATE.get("mouse", (w.width // 2, w.height // 2))
    STATE["mouse"] = (x, y)
    kw = dict(x=x, y=y, shift="shift" in mods, ctrl="ctrl" in mods, alt="alt" in mods, oskey="cmd" in mods)
    if unicode:
        kw["unicode"] = unicode
    w.event_simulate(type_, value, **kw)


def parse_combo(combo):
    parts = [p.strip().lower() for p in combo.split("+")]
    mods = set()
    for p in parts[:-1]:
        if p in ("cmd", "command", "super", "os"):
            mods.add("cmd")
        elif p == "mod":  # the platform's main modifier: cmd on macOS, ctrl elsewhere
            mods.add("cmd" if MAC else "ctrl")
        elif p in ("ctrl", "control"):
            mods.add("ctrl")
        elif p in ("alt", "option", "opt"):
            mods.add("alt")
        elif p == "shift":
            mods.add("shift")
        else:
            raise ValueError(f"unknown modifier {p!r}")
    key = parts[-1]
    if key in KEYS:
        return KEYS[key], mods
    if len(key) == 1 and key.isalpha():
        return key.upper(), mods
    if len(key) == 1 and key.isdigit():
        return DIGITS[int(key)], mods
    if len(key) == 1 and key in PUNCT:
        return PUNCT[key], mods
    return key.upper(), mods  # raw Blender event type, e.g. NUMPAD_PERIOD


MOD_KEYS = {"shift": "LEFT_SHIFT", "ctrl": "LEFT_CTRL", "alt": "LEFT_ALT", "cmd": "OSKEY"}


def key_events(combo, mods_down=True):
    t, mods = parse_combo(combo)
    for m in sorted(mods):
        ev(MOD_KEYS[m], "PRESS", mods=mods)
    ev(t, "PRESS", mods=mods)
    ev(t, "RELEASE", mods=mods)
    for m in sorted(mods):
        ev(MOD_KEYS[m], "RELEASE")


def char_events(ch):
    if ch == "\n":
        ev("RET", "PRESS"); ev("RET", "RELEASE"); return
    if ch == "\t":
        ev("TAB", "PRESS"); ev("TAB", "RELEASE"); return
    shift = False
    base = ch
    if ch.isalpha() and ch.isascii():
        t, shift = ch.upper(), ch.isupper()
    elif ch.isdigit() and ch.isascii():
        t = DIGITS[int(ch)]
    elif ch in PUNCT:
        t = PUNCT[ch]
    elif ch in SHIFTED:
        base, shift = SHIFTED[ch], True
        t = PUNCT.get(base) or DIGITS[int(base)]
    else:
        t = "A"  # non-ASCII: the text arrives through unicode, the key type is irrelevant
    mods = {"shift"} if shift else set()
    ev(t, "PRESS", unicode=ch, mods=mods)
    ev(t, "RELEASE", mods=mods)


def redraw_all():
    for a in win().screen.areas:
        a.tag_redraw()
        for r in a.regions:
            r.tag_redraw()


# ---------------------------------------------------------------------------- commands (generators)
# A command yields delays in seconds (letting Blender process events and redraw) and returns its result.

def cmd_shot(req):
    path = req.get("path") or "/tmp/pn-ui-shot.png"
    for _ in range(int(req.get("settle", 8))):
        redraw_all()
        yield 0.1
    w = win()
    with bpy.context.temp_override(window=w):
        bpy.ops.screen.screenshot(filepath=path, check_existing=False)
    img = bpy.data.images.load(path, check_existing=False)
    iw, ih = img.size[:]
    crop = req.get("crop")  # x, y, w, h in screenshot pixels at the current scale: full-resolution zoom
    if crop:
        import numpy as np
        s = STATE["scale"]
        x, y, cw, ch = (int(round(v * s)) for v in crop)
        px = np.empty(iw * ih * 4, np.float32)
        img.pixels.foreach_get(px)
        px = px.reshape(ih, iw, 4)[::-1][y:y + ch, x:x + cw][::-1].copy()
        out = bpy.data.images.new("pn_ui_crop", px.shape[1], px.shape[0], alpha=True)
        out.pixels.foreach_set(px.ravel())
        out.filepath_raw, out.file_format = path, "PNG"
        out.save()
        bpy.data.images.remove(out)
        bpy.data.images.remove(img)
        return {"path": path, "size": [int(px.shape[1]), int(px.shape[0])]}
    if iw > SHOT_MAX_W:
        nh = int(ih * SHOT_MAX_W / iw)
        img.scale(SHOT_MAX_W, nh)
        img.filepath_raw = path
        img.save()
        sw, sh = SHOT_MAX_W, nh
    else:
        sw, sh = iw, ih
    bpy.data.images.remove(img)
    STATE["scale"], STATE["h"] = iw / sw, ih
    if sw < 16:
        return {"error": "empty capture: the Blender window is not visible on screen (other Space, minimized or screen locked)"}
    return {"path": path, "size": [sw, sh]}


def cmd_move(req):
    ev("MOUSEMOVE", "NOTHING", *to_win(req["x"], req["y"]))
    yield 0.05
    return {}


def cmd_click(req):
    b = BUTTONS[req.get("button", "left")]
    mods = set(req.get("mods", []))
    x, y = to_win(req["x"], req["y"])
    ev("MOUSEMOVE", "NOTHING", x, y)
    yield 0.2  # hover first: buttons activate on mouse-over
    for m in sorted(mods):
        ev(MOD_KEYS[m], "PRESS", mods=mods)
    ev(b, "PRESS", x, y, mods=mods)
    yield 0.06
    ev(b, "RELEASE", x, y, mods=mods)
    if req.get("double"):
        yield 0.05
        ev(b, "PRESS", x, y, mods=mods)
        yield 0.03
        ev(b, "RELEASE", x, y, mods=mods)
        yield 0.05
        # Simulated events never update Blender's last-press time, so the second press is not turned
        # into DOUBLE_CLICK. Dispatch the double-click keymap entries of the area under the mouse instead.
        _double_click(b, x, y, mods)
    for m in sorted(mods):
        ev(MOD_KEYS[m], "RELEASE")
    yield 0.15
    return {}


def _area_at(x, y):
    w = win()
    for a in w.screen.areas:
        if a.x <= x < a.x + a.width and a.y <= y < a.y + a.height:
            r = next((r for r in a.regions if r.x <= x < r.x + r.width and r.y <= y < r.y + r.height), None)
            return a, r
    return None, None


def _double_click(button, x, y, mods):
    """Keymap double-clicks only. Widgets that act on DOUBLE_CLICK themselves (renaming in a list) do not get one:
    use their other route (ctrl+click renames a list item)."""
    area, reg = _area_at(x, y)
    if area is None or reg is None:
        return
    space = area.type
    kc = bpy.context.window_manager.keyconfigs.user
    want = {"shift": "shift" in mods, "ctrl": "ctrl" in mods, "alt": "alt" in mods, "oskey": "cmd" in mods}
    cands = []
    for km in kc.keymaps:
        if km.space_type not in (space, "EMPTY") or km.region_type != reg.type:
            continue
        if km.space_type == "EMPTY" and km.name not in ("Window", "Screen"):
            continue
        for kmi in km.keymap_items:
            if kmi.active and kmi.type == button and kmi.value == "DOUBLE_CLICK" and \
                    all(getattr(kmi, k) in (v, -1) if not isinstance(getattr(kmi, k), bool) else getattr(kmi, k) == v
                        for k, v in want.items()):
                cands.append((km.space_type == "EMPTY", kmi))
    cands.sort(key=lambda c: c[0])
    with bpy.context.temp_override(window=win(), area=area, region=reg):
        for _, kmi in cands:
            mod, name = kmi.idname.split(".", 1)
            op = getattr(getattr(bpy.ops, mod, None), name, None)
            if op is None or not op.poll():
                continue
            props = {k: getattr(kmi.properties, k) for k in kmi.properties.bl_rna.properties.keys()
                     if k != "rna_type" and kmi.properties.is_property_set(k)} if kmi.properties else {}
            try:
                res = op("INVOKE_DEFAULT", **props)
            except Exception as e:  # noqa: BLE001
                print("PN-UI double-click", kmi.idname, e, flush=True)
                continue
            print("PN-UI double-click ->", kmi.idname, res, flush=True)
            if "PASS_THROUGH" not in res and "CANCELLED" not in res:
                return



def cmd_drag(req):
    b = BUTTONS[req.get("button", "left")]
    mods = set(req.get("mods", []))
    x0, y0 = to_win(req["x"], req["y"])
    x1, y1 = to_win(req["x2"], req["y2"])
    ev("MOUSEMOVE", "NOTHING", x0, y0)
    yield 0.2
    for m in sorted(mods):
        ev(MOD_KEYS[m], "PRESS", mods=mods)
    ev(b, "PRESS", x0, y0, mods=mods)
    yield 0.05
    steps = 12
    for i in range(1, steps + 1):
        ev("MOUSEMOVE", "NOTHING", x0 + (x1 - x0) * i // steps, y0 + (y1 - y0) * i // steps, mods=mods)
        yield 0.03
    ev(b, "RELEASE", x1, y1, mods=mods)
    for m in sorted(mods):
        ev(MOD_KEYS[m], "RELEASE")
    yield 0.15
    return {}


def cmd_scroll(req):
    x, y = to_win(req["x"], req["y"])
    mods = set(req.get("mods", []))
    ev("MOUSEMOVE", "NOTHING", x, y)
    yield 0.05
    n = int(req.get("amount", 1))
    t = "WHEELUPMOUSE" if n > 0 else "WHEELDOWNMOUSE"
    for _ in range(abs(n)):
        ev(t, "PRESS", x, y, mods=mods)
        yield 0.03
    yield 0.1
    return {}


def cmd_key(req):
    for combo in req["keys"]:
        key_events(combo)
        yield 0.06
    yield 0.1
    return {}


def cmd_type(req):
    text = req["text"]
    for i, ch in enumerate(text):
        char_events(ch)
        if i % 8 == 7:
            yield 0.01
    yield 0.15
    return {}


def cmd_paste(req):
    """Put text on the clipboard and press the paste shortcut, like pasting from another app."""
    bpy.context.window_manager.clipboard = req["text"]
    key_events("mod+v")
    yield 0.2
    return {}


def cmd_drop(req):
    """Drop files from the OS onto the window at x, y (what dragging from Finder does)."""
    x, y = to_win(req["x"], req["y"])
    ev("MOUSEMOVE", "NOTHING", x, y)
    yield 0.1
    w = win()
    area = next((a for a in w.screen.areas if a.x <= x < a.x + a.width and a.y <= y < a.y + a.height), None)
    if area is None:
        return {"error": "no area under the drop point"}
    region = next((r for r in area.regions if r.type == "WINDOW"), None)
    paths = [os.path.abspath(os.path.expanduser(p)) for p in req["paths"]]
    handlers = [fh for fh in bpy.types.FileHandler.__subclasses__()]
    ext = {os.path.splitext(p)[1].lower() for p in paths}
    with bpy.context.temp_override(window=w, area=area, region=region):
        for fh in handlers:
            exts = set(getattr(fh, "bl_file_extensions", "").lower().split(";"))
            op = getattr(fh, "bl_import_operator", "")
            if not op or not ext <= exts:
                continue
            if hasattr(fh, "poll_drop") and not fh.poll_drop(bpy.context):
                continue
            mod, name = op.split(".")
            fn = getattr(getattr(bpy.ops, mod), name)
            if not fn.poll():
                continue
            if len(paths) == 1 and not os.path.isdir(paths[0]):
                fn("INVOKE_DEFAULT", filepath=paths[0])
            else:
                d = os.path.dirname(paths[0])
                fn("INVOKE_DEFAULT", directory=d, files=[{"name": os.path.basename(p)} for p in paths])
            yield 0.3
            return {"handler": fh.bl_idname}
    return {"error": f"no file handler accepts {sorted(ext)} in the {area.type} area"}


def cmd_events(req):
    """Low level: [[type, value, x, y, delay], ...] in screenshot pixels."""
    for type_, value, x, y, delay in req["events"]:
        ev(type_, value, *to_win(x, y))
        yield delay
    return {}


def cmd_info(req):
    w = win()
    yield 0
    return {"window": [w.width, w.height], "windows": len(bpy.context.window_manager.windows), "scale": STATE["scale"],
            "areas": [{"type": a.type, "ui_type": a.ui_type, "x": a.x, "y": a.y, "w": a.width, "h": a.height}
                      for a in w.screen.areas],
            "file": bpy.data.filepath}


def cmd_quit(req):
    yield 0
    bpy.app.timers.register(lambda: bpy.ops.wm.quit_blender() and None, first_interval=0.3)
    return {"bye": True}


COMMANDS = {k[4:]: v for k, v in globals().items() if k.startswith("cmd_")}


# ---------------------------------------------------------------------------- loop

def _reply(conn, obj):
    try:
        conn.sendall((json.dumps(obj) + "\n").encode())
    finally:
        conn.close()


def tick():
    while True:
        try:
            conn, _ = _srv.accept()
        except BlockingIOError:
            break
        conn.settimeout(2.0)
        buf = b""
        try:
            while not buf.endswith(b"\n"):
                part = conn.recv(65536)
                if not part:
                    break
                buf += part
            req = json.loads(buf)
        except Exception as e:  # noqa: BLE001
            _reply(conn, {"error": f"bad request: {e}"})
            continue
        STATE["queue"].append((conn, req))
    now = time.time()
    if STATE["job"] is None and STATE["queue"]:
        conn, req = STATE["queue"].pop(0)
        fn = COMMANDS.get(req.get("cmd"))
        if fn is None:
            _reply(conn, {"error": f"unknown command {req.get('cmd')!r}; known: {sorted(COMMANDS)}"})
        else:
            STATE["job"] = (conn, fn(req))
            STATE["wake"] = now
    if STATE["job"] is not None and now >= STATE["wake"]:
        conn, gen = STATE["job"]
        try:
            STATE["wake"] = now + (next(gen) or 0)
        except StopIteration as stop:
            STATE["job"] = None
            _reply(conn, {"ok": True, **(stop.value or {})})
        except Exception as e:  # noqa: BLE001
            STATE["job"] = None
            import traceback
            _reply(conn, {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-1500:]})
    return 0.02


bpy.app.timers.register(tick, first_interval=0.5, persistent=True)
print(f"PN-UI listening on 127.0.0.1:{PORT}", flush=True)
