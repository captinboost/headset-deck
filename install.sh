#!/bin/bash
# Installs for the current user only. No sudo needed.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=~/.local/share/headset-deck
for c in pactl parec pw-cli pw-dump pw-cat systemctl; do command -v $c >/dev/null || { echo "Missing: $c"; exit 1; }; done
/usr/bin/python3 -I -c 'import PySide6.QtWidgets, PySide6.QtNetwork, numpy' || { echo "Missing: PySide6 or numpy (packages pyside6 and python-numpy)"; exit 1; }
command -v headsetcontrol >/dev/null || echo "Note: without headsetcontrol there's no battery level or sidetone."
mkdir -p "$app/headset_deck" ~/.local/bin ~/.local/share/applications
install -m644 "$here"/headset_deck/*.py "$here"/headset_deck/*.png "$here"/headset_deck/hrir.wav "$app/headset_deck/"
install -m755 "$here/headset-deck" "$app/headset-deck"
icons=~/.local/share/icons/hicolor/256x256/apps
mkdir -p "$icons"
(cd "$app" && QT_QPA_PLATFORM=offscreen /usr/bin/python3 headset_deck/theme.py "$icons/headset-deck.png") || echo "Note: couldn't draw the menu icon."
ln -sfn "$app/headset-deck" ~/.local/bin/headset-deck
sed "s|^Exec=.*|Exec=$app/headset-deck|" "$here/headset-deck.desktop" > ~/.local/share/applications/headset-deck.desktop
echo "Installed. Open Headset Deck from your app menu or launcher."
