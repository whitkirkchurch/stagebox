#!/usr/bin/env bash
# Install stagebox custom RGB matrix scripts into this machine's QLC+ user folder.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${ROOT}/files/qlcplus/rgbscripts"

case "$(uname -s)" in
  Darwin)
    DEST="${HOME}/Library/Application Support/QLC+/RGBScripts"
    ;;
  Linux)
    DEST="${HOME}/.qlcplus/rgbscripts"
    ;;
  *)
    echo "Unsupported OS; copy *.js from ${SRC} into your QLC+ RGBScripts path manually." >&2
    exit 1
    ;;
esac

mkdir -p "${DEST}"
cp -v "${SRC}"/*.js "${DEST}/"
echo "Installed to: ${DEST}"
echo "Restart QLC+ or re-open RGB Matrix Editor → Pattern to pick 'Selectable Colour Cycle'."
