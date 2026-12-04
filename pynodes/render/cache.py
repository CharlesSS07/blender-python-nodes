import os
import tempfile

_dir = None


def cache_dir():
    global _dir
    if _dir is None or not os.path.isdir(_dir):
        try:
            import bpy

            _dir = bpy.utils.extension_path_user(__package__.rsplit(".", 1)[0], path="cache", create=True)
        except Exception:
            _dir = tempfile.mkdtemp(prefix="pynodes-cache-")
    return _dir


def path_for(name):
    return os.path.join(cache_dir(), name)
