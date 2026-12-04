#!/usr/bin/env bash
# Download the pyzmq wheels the extension bundles (Blender's Python is 3.13; pyzmq ships abi3 wheels).
set -euo pipefail
cd "$(dirname "$0")/../pynodes"
mkdir -p wheels
PY="${BLENDER_PYTHON:-python3}"
for plat in macosx_10_15_universal2 manylinux_2_28_x86_64 win_amd64; do
  "$PY" -m pip download "pyzmq==27.3.0" --only-binary=:all: --no-deps --python-version 3.13 --platform "$plat" -d wheels -q
done
ls wheels
