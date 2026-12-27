#!/bin/bash
# Removes the app, its sound processing and its settings.
set -euo pipefail
rm -f ~/.local/share/icons/hicolor/256x256/apps/headset-deck.png
rm -f ~/.config/autostart/headset-deck.desktop ~/.local/bin/headset-deck ~/.local/share/applications/headset-deck.desktop
rm -f ~/.config/pipewire/filter-chain.conf.d/headset-sound.conf ~/.config/headset-deck/settings.json ~/.config/headset-deck/backups/settings-*.json
rmdir ~/.config/headset-deck/backups 2>/dev/null || true
rm -rf ~/.local/share/headset-deck
rmdir ~/.config/headset-deck 2>/dev/null || true
# Other filter chains may use this service, so only turn it off when none are left.
if [ -z "$(ls -A ~/.config/pipewire/filter-chain.conf.d 2>/dev/null)" ]; then systemctl --user disable --now filter-chain.service
else systemctl --user restart filter-chain.service; fi
echo "Removed. Pick your headset in the speaker menu if there's no sound."
[ ! -e /etc/udev/rules.d/70-headset-deck.rules ] || echo "One small system file is left. To remove it too: sudo rm /etc/udev/rules.d/70-headset-deck.rules"
