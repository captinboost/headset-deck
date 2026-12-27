#!/bin/bash
# Headset Deck installer for Arch, Fedora, Debian, Ubuntu and openSUSE, and systems based on them.
# Installs the packages it needs, then the app for the current user.
#   bash Headset-Deck-Installer.run               normal
#   bash Headset-Deck-Installer.run --noconfirm   no questions (sudo may still ask for a password)
set -uo pipefail
self=$(realpath "$0")
confirm=()
hold=
for a in "$@"; do
  case $a in
    --noconfirm) confirm=(yes) ;;
    --hold) hold=1 ;;
  esac
done

# Double-clicked: open a terminal so the password prompt has somewhere to go.
if [ ! -t 0 ] && [ -z "$hold" ] && [ -z "${confirm:-}" ]; then
  for t in konsole kitty alacritty foot ghostty gnome-terminal kgx xfce4-terminal xterm; do
    command -v "$t" >/dev/null || continue
    case $t in
      gnome-terminal|kgx) exec "$t" -- bash "$self" --hold ;;
      xfce4-terminal) exec "$t" -x bash "$self" --hold ;;
      kitty|foot) exec "$t" bash "$self" --hold ;;
      *) exec "$t" -e bash "$self" --hold ;;
    esac
  done
  echo "Please run this in a terminal: bash $self"
  exit 1
fi

finish() {
  [ -n "$hold" ] && read -rp "Press Enter to close this window. "
  exit "$1"
}
stop() {
  printf '\nSTOPPED: %s\n' "$1"
  finish 1
}

echo "=== Headset Deck installer ==="
[ "$(id -u)" != 0 ] || stop "Run this as yourself, not with sudo. It asks for your password when it needs it."
[ ! -e /run/ostree-booted ] || stop "This system is read-only (like Bazzite or Silverblue), and this installer can't add packages to it yet. Nothing was changed."

# Which family of Linux is this?
os=$(. /etc/os-release 2>/dev/null; echo " ${ID:-} ${ID_LIKE:-} ")
case $os in
  *" arch "*) family=arch ;;
  *" nobara "*) family=fedora ;;
  *" rhel "*|*" centos "*) family= ;;
  *" fedora "*) family=fedora ;;
  *" debian "*|*" ubuntu "*) family=debian ;;
  *suse*) family=suse ;;
  *) family= ;;
esac
lights_rule=1  # HeadsetControl brings its own rule where it's packaged
case $family in
  arch)
    packages=(pyside6 python-numpy headsetcontrol pipewire pipewire-audio pipewire-pulse wireplumber libpulse)
    lights_rule=
    has() { pacman -Qq "$1"; }
    missing() { pacman -T "${packages[@]}"; }
    # Arch installs new packages safely only together with a full update.
    get() { sudo pacman -Syu --needed ${confirm:+--noconfirm} "$@"; } ;;
  fedora)
    packages=(python3-pyside6 python3-numpy headsetcontrol pipewire pipewire-pulseaudio pipewire-utils
              wireplumber pulseaudio-utils)
    lights_rule=
    has() { rpm -q "$1"; }
    get() { sudo dnf install ${confirm:+-y} "$@"; } ;;
  debian)
    packages=(python3-pyside6.qtwidgets python3-pyside6.qtnetwork python3-numpy qt6-wayland pipewire
              pipewire-bin pipewire-pulse wireplumber pulseaudio-utils)
    has() { [ "$(dpkg-query -W -f '${db:Status-Status}' "$1" 2>/dev/null)" = installed ]; }
    get() {
      sudo apt-get update || return 1
      [[ $(LC_ALL=C apt-cache policy python3-pyside6.qtwidgets) == *"Candidate: "[0-9]* ]] ||
        stop "This version doesn't have PySide6, which the app's window needs. It takes Ubuntu 25.10, Debian 13 or newer. Nothing was changed."
      sudo apt-get install ${confirm:+-y} "$@"
    } ;;
  suse)
    [ -x /usr/bin/python3 ] || sudo zypper ${confirm:+--non-interactive} install python3 || stop "Python 3 didn't install."
    py=$(/usr/bin/python3 -c 'import sys; print("python%d%d" % sys.version_info[:2])') || stop "Python 3 isn't working."
    packages=("$py-pyside6" "$py-numpy" qt6-wayland pipewire pipewire-tools pipewire-pulseaudio wireplumber pulseaudio-utils)
    has() { rpm -q "$1"; }
    get() { sudo zypper ${confirm:+--non-interactive} install "$@"; } ;;
  *) stop "This installer doesn't know this kind of Linux yet. It works on Arch, Fedora, Debian, Ubuntu and openSUSE. Nothing was changed." ;;
esac
if [ $family != arch ]; then
  missing() { for p in "${packages[@]}"; do has "$p" >/dev/null 2>&1 || echo "$p"; done; }
fi
if has pulseaudio >/dev/null 2>&1; then
  stop "This PC uses the older PulseAudio sound system, and Headset Deck needs PipeWire. Switching changes the sound for the whole PC, so get a hand with that first. Nothing was changed."
fi

echo "1/3  Checking what's missing..."
need=$(missing)
if [ -n "$need" ]; then
  echo "     Needs:" $need
  if [ $family = arch ]; then
    bold=; plain=
    [ -t 1 ] && bold=$'\e[1;33m' plain=$'\e[0m'
    echo
    echo "$bold  ==================================================================="
    echo "   THIS UPDATES YOUR WHOLE SYSTEM, SO EXPECT A LOT OF DOWNLOADS."
    echo "   Most of them are your normal system updates, not Headset Deck."
    echo "   Arch only adds new packages safely together with a full update."
    echo "  ===================================================================$plain"
    echo
  fi
  echo "     Have a look at the list, then answer Y to go ahead."
  echo
  # shellcheck disable=SC2086
  get $need || stop "The packages didn't install, so the app wasn't installed either. If a download was slow or failed, just run this again: it keeps what it already has."
else
  echo "     Everything is already here."
fi
rule=/etc/udev/rules.d/70-headset-deck.rules
if [ -n "$lights_rule" ] && [ ! -e $rule ]; then
  need="$need rule"
  echo "     Letting you control the lights on Logitech headsets..."
  echo 'KERNEL=="hidraw*", SUBSYSTEM=="hidraw", ATTRS{idVendor}=="046d", ATTRS{idProduct}=="0a5b|0a5c|0a87|0a89|0ab5|0afe", TAG+="uaccess"' |
    { sudo mkdir -p ${rule%/*} && sudo tee $rule >/dev/null; } || echo "     That didn't work, so light colours may not either."
fi
if [ -n "$need" ]; then
  # Lets the app reach a headset that was already plugged in.
  sudo udevadm control --reload 2>/dev/null && sudo udevadm trigger --subsystem-match=hidraw 2>/dev/null
fi

echo "2/3  Installing Headset Deck..."
work=$(mktemp -d) || stop "Couldn't make a temporary folder."
trap 'rm -rf "$work"' EXIT
sed '1,/^__FILES__$/d' "$self" | base64 -d | tar -xz -C "$work" || stop "This installer file is damaged. Download it again."
pkill -u "$(id -u)" -f '/share/headset-deck/headset-deck' && sleep 1
bash "$work/headset-deck/install.sh" || stop "The app didn't install."

echo "3/3  Starting it..."
if pactl info 2>/dev/null | grep -q PipeWire; then
  setsid -f "$HOME/.local/share/headset-deck/headset-deck" >/dev/null 2>&1 </dev/null
  echo
  echo "All done! Headset Deck should be open."
  echo "To open it again: use your app menu or launcher, or run  ~/.local/bin/headset-deck"
else
  echo
  echo "Installed! Restart the PC, then open Headset Deck from your app menu or launcher, or run  ~/.local/bin/headset-deck"
fi
command -v headsetcontrol >/dev/null || echo "Battery level, and hearing yourself through the headset's own mic, need HeadsetControl, which this system doesn't offer as a package."
echo "If sound or graphics act up after the update, restart the PC first."
finish 0
exit
__FILES__
