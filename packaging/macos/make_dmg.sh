#!/usr/bin/env bash
# Disk image of the macOS application:  bash packaging/macos/make_dmg.sh <output.dmg>
# after "pyinstaller packaging/msparser.spec" (which writes dist/MSparser.app).
# The image shows MSparser.app next to a link to Applications: drag one onto the other.
set -euo pipefail
out="$1"
stage="$(mktemp -d)"
ditto dist/MSparser.app "$stage/MSparser.app"
ln -s /Applications "$stage/Applications"
mkdir -p "$(dirname "$out")"
for attempt in 1 2 3; do  # hdiutil fails now and then with "Resource busy"
  if hdiutil create -volname MSparser -srcfolder "$stage" -ov -format UDZO "$out"; then break; fi
  [ "$attempt" = 3 ] && exit 1
  sleep 10
done
rm -rf "$stage"
echo "disk image: $out"
