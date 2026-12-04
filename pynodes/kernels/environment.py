"""Finding interpreters, tools and the user's login PATH.

Blender started from the Dock or Finder inherits a minimal PATH, so `!ls` works
but `!ffmpeg`, `!nvidia-smi` or `!conda` would not. The login shell's PATH is
read once and used for every kernel and shell command.
"""

import functools
import os
import shutil
import subprocess
import sys
import threading

_login_env = None
_lock = threading.Lock()


def login_env():
    """os.environ with PATH taken from the user's login shell (cached)."""
    global _login_env
    with _lock:
        if _login_env is not None:
            return dict(_login_env)
        env = os.environ.copy()
        if os.name == "posix":
            sh = os.environ.get("SHELL") or "/bin/zsh"
            try:
                out = subprocess.run([sh, "-ilc", "printf '\\n__PNPATH__%s__PNPATH__\\n' \"$PATH\""],
                                     capture_output=True, text=True, timeout=8, stdin=subprocess.DEVNULL).stdout
                if "__PNPATH__" in out:
                    path = out.split("__PNPATH__")[1]
                    if path:
                        env["PATH"] = path
            except Exception:
                pass
            extra = ["/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.local/bin")]
            parts = env.get("PATH", "").split(os.pathsep)
            for e in extra:
                if os.path.isdir(e) and e not in parts:
                    parts.append(e)
            env["PATH"] = os.pathsep.join(parts)
        # Blender's own Python must not leak into child interpreters
        for k in ("PYTHONHOME", "PYTHONPATH"):
            env.pop(k, None)
        _login_env = env
        return dict(env)


def which(name):
    return shutil.which(name, path=login_env().get("PATH"))


@functools.lru_cache(maxsize=64)
def has_ipykernel(python):
    try:
        r = subprocess.run([python, "-c", "import ipykernel, sys; print(sys.version.split()[0])"],
                           capture_output=True, text=True, timeout=30, env=login_env(),
                           stdin=subprocess.DEVNULL)
        return r.returncode == 0
    except Exception:
        return False


def managed_env_dir():
    """Directory for the interpreter created by the 'Create Kernel Environment' operator."""
    try:
        import bpy

        return bpy.utils.extension_path_user(__package__.rsplit(".", 1)[0], path="kernel-env", create=True)
    except Exception:
        return os.path.join(os.path.expanduser("~"), ".pynodes", "kernel-env")


def env_python(env_dir):
    if os.name == "nt":
        return os.path.join(env_dir, "Scripts", "python.exe")
    return os.path.join(env_dir, "bin", "python")


def candidate_pythons(extra=()):
    seen = []

    def add(p):
        if p and os.path.isfile(p) and p not in seen:
            seen.append(p)

    for p in extra:
        add(os.path.expanduser(p))
    add(env_python(managed_env_dir()))
    for name in ("python3", "python"):
        add(which(name))
    home = os.path.expanduser("~")
    for p in ("miniconda3/bin/python", "anaconda3/bin/python", "miniforge3/bin/python", "mambaforge/bin/python"):
        add(os.path.join(home, p))
    add("/opt/homebrew/bin/python3")
    add("/usr/local/bin/python3")
    add("/usr/bin/python3")
    return seen


def default_python(preferred=""):
    """First interpreter that can run ipykernel, or ''."""
    for p in candidate_pythons([preferred] if preferred else []):
        if has_ipykernel(p):
            return p
    return ""


ENV_PACKAGES = ["ipykernel", "numpy", "matplotlib", "pandas", "pillow", "requests"]


def create_env_command(env_dir, packages=ENV_PACKAGES):
    """Shell command list(s) that build a kernel environment. Prefers uv, falls back to venv+pip."""
    uv = which("uv")
    py = env_python(env_dir)
    if uv:
        return [[uv, "venv", "--seed", "--python", "3.12", env_dir],
                [uv, "pip", "install", "--python", py] + list(packages)]
    base = which("python3") or sys.executable
    return [[base, "-m", "venv", env_dir], [py, "-m", "pip", "install"] + list(packages)]


def find_tool(name, preferred=""):
    if preferred and os.path.isfile(os.path.expanduser(preferred)):
        return os.path.expanduser(preferred)
    return which(name) or ""


BROWSER_CANDIDATES = {
    "darwin": [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Vivaldi.app/Contents/MacOS/Vivaldi",
    ],
    "win32": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ],
}


def find_browser(preferred=""):
    """A Chromium-family browser used headless to rasterize HTML outputs.

    Brave is not auto-detected: its headless mode hangs on macOS and it contacts Brave's update servers on a
    fresh profile. It can still be set explicitly in the preferences."""
    if preferred and os.path.isfile(os.path.expanduser(preferred)):
        return os.path.expanduser(preferred)
    for p in BROWSER_CANDIDATES.get(sys.platform, []):
        if os.path.isfile(p):
            return p
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                 "microsoft-edge", "chrome"):
        p = which(name)
        if p:
            return p
    return ""
