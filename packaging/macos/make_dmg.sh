#!/usr/bin/env bash
# Disk image of the macOS application:  bash packaging/macos/make_dmg.sh <output.dmg>
# after "pyinstaller packaging/msparser.spec" (which writes dist/MSparser.app).
# The image shows MSparser.app next to a link to Applications: drag one onto the other.
set -euo pipefail
out="$1"
stage="$(mktemp -d)"
cp -R dist/MSparser.app "$stage/"
ln -s /Applications "$stage/Applications"
mkdir -p "$(dirname "$out")"
hdiutil create -volname MSparser -srcfolder "$stage" -ov -format UDZO "$out"
rm -rf "$stage"
echo "disk image: $out"
