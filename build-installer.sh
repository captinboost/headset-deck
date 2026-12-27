#!/bin/bash
# Packs the app into one file: dist/Headset-Deck-Installer.run
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p dist
out=dist/Headset-Deck-Installer.run
{ cat installer-head.sh
  tar -cz --owner=0 --group=0 --numeric-owner --transform 's|^|headset-deck/|' \
    headset_deck/*.py headset_deck/*.png headset_deck/hrir.wav headset-deck headset-deck.desktop install.sh uninstall.sh README.md LICENSE ARTWORK.md | base64; } > "$out"
chmod +x "$out"
ls -lh "$out"
