#!/usr/bin/env bash
# Build the Linux or macOS application. Run from the repository root:  bash packaging/build.sh
# Result: dist/MSparser/MSparser (Linux) or dist/MSparser.app and dist/release/MSparser-macos.dmg (macOS)
set -euo pipefail
python3 -m venv .build-venv
source .build-venv/bin/activate
python -m pip install --upgrade pip
pip install ".[ui,app]"
python packaging/make_icon.py build/icon
pyinstaller --noconfirm packaging/msparser.spec
if [ "$(uname)" = "Darwin" ]; then
  bash packaging/macos/make_dmg.sh dist/release/MSparser-macos.dmg
  echo "Built: dist/MSparser.app and dist/release/MSparser-macos.dmg"
else
  echo "Built: dist/MSparser/MSparser  (distribute the whole dist/MSparser folder)"
fi
