#!/usr/bin/env bash
# Build the extension zip into dist/ and (optionally) install it.
#   tools/build.sh            build only
#   tools/build.sh install    build and install into Blender's user_default repository
# Set BLENDER to choose the executable; BLENDER_USER_RESOURCES to install into an isolated profile.
set -euo pipefail
cd "$(dirname "$0")/.."
BLENDER="${BLENDER:-/Applications/Blender.app/Contents/MacOS/Blender}"
[ -d pynodes/wheels ] && ls pynodes/wheels/*.whl >/dev/null 2>&1 || tools/fetch_wheels.sh
mkdir -p dist
find pynodes -name __pycache__ -type d -prune -exec rm -rf {} +
"$BLENDER" --factory-startup -q -c extension build --source-dir pynodes --output-dir dist
ZIP=$(ls -t dist/pynodes-*.zip | head -1)
echo "built $ZIP"
if [ "${1:-}" = "install" ]; then
  "$BLENDER" --factory-startup -q -c extension install-file -r user_default -e "$ZIP"
fi
