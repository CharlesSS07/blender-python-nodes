"""Video playback on the canvas: ffmpeg decodes RGBA frames on a thread, the draw
handler uploads the newest frame to a GPU texture."""

import json
import os
import subprocess
import threading
import time

_info = {}  # path -> dict | None (None while probing / failed)
_probing = set()
_players = {}  # path -> Player
_ended = threading.Event()  # a playback thread stopped on its own (end of file or error)


def sync_nodes():
    """Main thread: reset Play toggles of video nodes whose player stopped by itself."""
    if not _ended.is_set():
        return
    _ended.clear()
    import bpy

    for tree in bpy.data.node_groups:
        if tree.bl_idname != "PNCanvasTree":
            continue
        for n in tree.nodes:
            if n.bl_idname == "PNVideoNode" and n.playing:
                p = _players.get(n.abspath())
                if p is None or not p.playing:
                    n.playing = False
MAX_DECODE_WIDTH = 1280


_tools = {}


def resolve_tools(force=False):
    """Main thread only (reads add-on preferences). Worker threads use the cached paths."""
    if _tools and not force:
        return
    from .. import prefs
    from ..kernels import environment

    f = environment.find_tool("ffmpeg", prefs.get().ffmpeg)
    probe = ""
    if f:
        cand = os.path.join(os.path.dirname(f), "ffprobe" + (".exe" if f.endswith(".exe") else ""))
        probe = cand if os.path.exists(cand) else ""
    _tools["ffmpeg"] = f
    _tools["ffprobe"] = probe or environment.which("ffprobe") or ""


def ffmpeg():
    return _tools.get("ffmpeg", "")


def ffprobe():
    return _tools.get("ffprobe", "")


def _probe(path):
    info = None
    try:
        probe = ffprobe()
        if probe:
            r = subprocess.run([probe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=width,height,r_frame_rate,avg_frame_rate:format=duration", "-of", "json",
                                path], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
            js = json.loads(r.stdout or "{}")
            st = (js.get("streams") or [{}])[0]
            num, _, den = (st.get("avg_frame_rate") or st.get("r_frame_rate") or "25/1").partition("/")
            fps = float(num) / float(den or 1) if float(den or 1) else 25.0
            info = {"width": int(st["width"]), "height": int(st["height"]), "fps": fps or 25.0,
                    "duration": float((js.get("format") or {}).get("duration") or 0)}
    except Exception as e:
        info = {"error": str(e)}
    _info[path] = info or {"error": "ffprobe not found"}
    _probing.discard(path)
    from ..kernels import runtime

    runtime.EVENTS.put(("__render__", ("video_info", path)))


def info_for(path):
    if not path:
        return None
    if path in _info:
        return _info[path]
    if path not in _probing and os.path.exists(path):
        resolve_tools()
        if not ffprobe():
            _info[path] = {"error": "ffmpeg/ffprobe not found"}
            return _info[path]
        _probing.add(path)
        threading.Thread(target=_probe, args=(path,), daemon=True).start()
        from ..kernels import runtime

        runtime.ensure_pump()
    return None


def status_text(path, info):
    if not path:
        return "no file"
    if not os.path.exists(path):
        return "missing file"
    resolve_tools()
    if not ffmpeg():
        return "install ffmpeg for playback"
    if info is None:
        return "probing..."
    if info.get("error"):
        return info["error"][:40]
    d = info.get("duration", 0)
    p = _players.get(path)
    if p is not None and p.error:
        return p.error[:60]
    t = p.position if p else 0.0
    return f"{_fmt(t)} / {_fmt(d)}   {info['width']}x{info['height']}  {info['fps']:.0f}fps"


def _fmt(s):
    s = max(0, s)
    return f"{int(s // 60)}:{int(s % 60):02d}"


class Player:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.frame = None
        self.fresh = False
        self.size = None
        self.position = 0.0
        self.playing = False
        self.loop = True
        self.thread = None
        self.proc = None
        self.texture = None
        self.stop_flag = False
        self.last_used = time.time()
        self.error = ""
        self.poster_tried = False

    def _decode_size(self, info):
        w, h = info["width"], info["height"]
        if w > MAX_DECODE_WIDTH:
            h = int(h * MAX_DECODE_WIDTH / w)
            w = MAX_DECODE_WIDTH
        return w - (w % 2), h - (h % 2)

    def _spawn(self, t, frames=None):
        info = info_for(self.path)
        if not info or info.get("error"):
            return None
        w, h = self._decode_size(info)
        self.size = (w, h)
        args = [ffmpeg(), "-v", "error", "-ss", f"{t:.3f}", "-i", self.path, "-an", "-vf", f"scale={w}:{h},vflip",
                "-f", "rawvideo", "-pix_fmt", "rgba"]
        if frames:
            args += ["-frames:v", str(frames)]
        args.append("-")
        return subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)

    def poster(self):
        if self.frame is not None or self.thread is not None or self.poster_tried or self.error:
            return
        info = info_for(self.path)
        if not info or info.get("error"):
            return
        self.poster_tried = True
        self.thread = threading.Thread(target=self._poster_run, daemon=True)
        self.thread.start()

    def _poster_run(self):
        try:
            dur = _info[self.path].get("duration") or 0
            # poster: a frame a little way in (first frames are often black or a title card)
            t = self.position if self.position > 0 else min(dur * 0.3, 3.0)
            proc = self._spawn(min(t, max(0.0, dur - 0.1)), frames=1)
            if proc:
                w, h = self.size
                data = proc.stdout.read(w * h * 4)
                proc.wait()
                if len(data) == w * h * 4:
                    with self.lock:
                        self.frame, self.fresh = data, True
                else:
                    self.error = "could not decode video"
            else:
                self.error = "video not readable"
        except Exception as e:
            self.error = f"decode failed: {e}"
        finally:
            self.thread = None
            from ..kernels import runtime

            runtime.EVENTS.put(("__render__", ("video_frame", self.path)))

    def play(self):
        """Main thread. Never blocks: a running poster decode just finishes on its own."""
        if self.playing or self.error:
            return
        resolve_tools()
        info = info_for(self.path)
        if not info or info.get("error"):
            return
        self.playing = True
        self.stop_flag = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        from ..kernels import runtime

        runtime.ensure_pump()

    def pause(self):
        self.playing = False
        self.stop_flag = True
        p = self.proc
        if p is not None:
            try:
                p.kill()
            except Exception:
                pass

    def _run(self):
        info = _info.get(self.path) or {}
        fps = info.get("fps", 25.0) or 25.0
        duration = info.get("duration", 0) or 0
        try:
            while not self.stop_flag:
                start_pos = self.position if self.position < duration - 0.05 else 0.0
                proc = self._spawn(start_pos)
                if proc is None:
                    self.error = "video not readable"
                    break
                self.proc = proc
                w, h = self.size
                n = w * h * 4
                t0 = time.perf_counter()
                k = 0
                while not self.stop_flag:
                    data = proc.stdout.read(n)
                    if len(data) < n:
                        break
                    target = t0 + k / fps
                    delay = target - time.perf_counter()
                    if delay > 0:
                        time.sleep(delay)
                    with self.lock:
                        self.frame, self.fresh = data, True
                    k += 1
                    self.position = start_pos + k / fps
                try:
                    proc.kill()
                except Exception:
                    pass
                if self.stop_flag:
                    break
                self.position = 0.0
                if not self.loop:
                    break
        finally:
            self.proc = None
            self.playing = False
            self.thread = None
            _ended.set()

    def gpu_texture(self):
        """Main thread only. Returns a GPUTexture with the newest frame (or None)."""
        import gpu
        import numpy as np

        self.last_used = time.time()
        with self.lock:
            data, fresh = self.frame, self.fresh
            self.fresh = False
        if data is None:
            self.poster()
            return self.texture
        if fresh or self.texture is None:
            w, h = self.size
            arr = np.frombuffer(data, dtype=np.uint8).astype(np.float32) * (1.0 / 255.0)
            buf = gpu.types.Buffer("FLOAT", w * h * 4, arr)
            self.texture = gpu.types.GPUTexture((w, h), format="RGBA8", data=buf)
        return self.texture


def player(path):
    p = _players.get(path)
    if p is None:
        p = _players[path] = Player(path)
    return p


def any_playing():
    return any(p.playing for p in _players.values())


def stop_all():
    for p in _players.values():
        p.pause()
    _players.clear()
    _info.clear()


def gc(max_idle=60.0):
    """Drop decoded frames of players that have not been drawn for a while."""
    now = time.time()
    for path, p in list(_players.items()):
        if not p.playing and now - p.last_used > max_idle:
            p.texture = None
            p.frame = None
            _players.pop(path, None)
