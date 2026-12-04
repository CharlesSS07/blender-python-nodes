"""Multilayer EXR display: Blender loads these with size (0, 0) and no pixels until a pass is picked.

The board shows the combined image instead: a Combined/plain RGB layer if there is one, else the sum of the RGB
passes (how Blender composes its own matcaps from diffuse + specular). Read with Blender's bundled OpenImageIO.
"""

import os

import bpy

_CACHE = {}  # path -> (mtime, pixels HxWx4 float32 bottom-up, w, h) or None


def _read(path):
    import numpy as np
    import OpenImageIO as oiio

    inp = oiio.ImageInput.open(path)
    if inp is None:
        return None
    try:
        spec = inp.spec()
        px = np.asarray(inp.read_image(0, 0, 0, spec.nchannels, "float"), dtype=np.float32)
        names = list(spec.channelnames)
    finally:
        inp.close()
    groups = {}
    for i, n in enumerate(names):
        layer, _, ch = n.rpartition(".")
        groups.setdefault(layer, {})[ch.upper()] = i
    rgb_groups = {k: v for k, v in groups.items() if all(c in v for c in "RGB")}
    if not rgb_groups:
        return None
    pick = next((k for k in ("", "Combined", "combined", "Composite", "RenderLayer.Combined") if k in rgb_groups), None)
    use = [rgb_groups[pick]] if pick is not None else list(rgb_groups.values())
    h, w = px.shape[:2]
    out = np.zeros((h, w, 4), np.float32)
    for g in use:
        out[..., :3] += px[..., [g["R"], g["G"], g["B"]]]
    alphas = [px[..., g["A"]] for g in use if "A" in g]
    out[..., 3] = np.maximum.reduce(alphas) if alphas else 1.0
    return np.ascontiguousarray(out[::-1]), w, h


def combined(img):
    """(pixels, w, h) for a multilayer EXR image, else None. Cached per file and modification time."""
    if img is None or img.type != "MULTILAYER":
        return None
    path = bpy.path.abspath(img.filepath)
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        if img.packed_file is None:
            return None
        path, mtime = _unpacked_copy(img), 0.0  # packed into a .blend from another machine
        if path is None:
            return None
    hit = _CACHE.get(path)
    if hit is None or hit[0] != mtime:
        try:
            data = _read(path)
        except Exception as e:  # noqa: BLE001
            print("pynodes: cannot read multilayer EXR", path, e)
            data = None
        hit = (mtime, data)
        _CACHE[path] = hit
    return hit[1]


def _unpacked_copy(img):
    import hashlib
    import tempfile

    data = img.packed_file.data
    path = os.path.join(tempfile.gettempdir(), "pynodes-exr-" + hashlib.sha1(data).hexdigest()[:16] + ".exr")
    if not os.path.exists(path):
        try:
            with open(path, "wb") as f:
                f.write(data)
        except OSError:
            return None
    return path


def image_size(img):
    """Image size, including multilayer EXRs whose Image.size is (0, 0)."""
    if img is None:
        return 0, 0
    w, h = img.size[:]
    if w > 0 and h > 0:
        return w, h
    c = combined(img)
    return (c[1], c[2]) if c else (0, 0)


_TEX = {}


def texture(img):
    """GPU texture of the combined image (scene linear), cached."""
    c = combined(img)
    if c is None:
        return None
    key = (img.name, id(c[0]))
    tex = _TEX.get(img.name)
    if tex is None or tex[0] != key:
        import gpu

        px, w, h = c
        buf = gpu.types.Buffer("FLOAT", w * h * 4, px.ravel())
        tex = (key, gpu.types.GPUTexture((w, h), format="RGBA16F", data=buf))
        _TEX[img.name] = tex
    return tex[1]
