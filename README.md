# Headset Deck
**By BoostNet Creations.** The Logitech headset app for Linux, because Logitech won't make you one.

![Headset Deck's equaliser](screenshots/equaliser.png)

Tone controls, a 16-band equaliser, virtual 7.1 and device controls for headsets on Linux.
An early version. It's used daily on one PC (CachyOS, KDE Plasma) with a Logitech G933. If you try it with another
headset, please open an issue to say what works and what doesn't.

- **Any headset:** bass, voices and treble, 16-band EQ, virtual 7.1, volume,
  and a live graph with a clipping warning.
- **Named presets** for sound and mic, with automatic backups of your settings.
- **Any mic:** volume, mute, 16-band EQ, noise reduction, level graph and a record-and-play-back test.
- **Logitech G933, G935, G633, G635 and G733:** light colours, breathe, flash, colour cycle and lights that follow the sound
  (only tried on a real G933).
- **Headsets that [HeadsetControl](https://github.com/Sapd/HeadsetControl) supports:** battery, lights, sidetone.

The sound runs in PipeWire's own `filter-chain` service, so it keeps working with the app closed.
The 7.1 mode is a virtual surround effect. It isn't Dolby or DTS.
It uses the KEMAR ear measurements by Bill Gardner and Keith Martin of the MIT Media Lab.

## Install
1. Download `Headset-Deck-Installer.run` from the [latest release](https://github.com/captinboost/headset-deck/releases/latest).
2. Save anything you're working on. On Arch and its relatives, the installer may update your whole system.
3. Open a terminal and run it as yourself, not with sudo:

       bash ~/Downloads/Headset-Deck-Installer.run

4. It lists the packages it needs. Type your password if asked, and answer **Y** to go ahead.
5. Open **Headset Deck** from your app menu, or run `~/.local/bin/headset-deck`.

If a download fails, run it again. To update later, run a newer installer over the top.

To build it from this code instead: `./build-installer.sh`. If you already have the packages, `./install.sh` sets up
just the app, with no sudo. `./uninstall.sh` removes the app, its processing and its settings.

| Distro | Tested on | Battery and sidetone |
|---|---|---|
| Arch, CachyOS and relatives | Arch, CachyOS | Yes |
| Fedora | 44 | Yes |
| Ubuntu | 26.04 | Install HeadsetControl yourself |
| Debian | 13 | Install HeadsetControl yourself |
| openSUSE | Tumbleweed | Install HeadsetControl yourself |

Apart from CachyOS, these were clean test systems with a pretend headset: installing, the window on Wayland, the
equaliser, 7.1, updating and removing all worked. Ubuntu 24.04, Linux Mint 22 and Debian 12 are too old, as they don't
have PySide6. Read-only systems such as Bazzite and Silverblue aren't supported yet.

Your PC must use PipeWire for sound, not PulseAudio. HeadsetControl, for battery level and sidetone, is optional.

## Hyprland, Sway, i3 and similar
Open it from your launcher or with `~/.local/bin/headset-deck`. Your sound settings load without the app.
These desktops often ignore the "Start in the tray when I log in" tick box, and the tray needs a bar that has one.
To start the app with the desktop, add `~/.local/bin/headset-deck --hidden` to its config. If there's no tray, the
window opens after about 30 seconds instead.

## To do
- [ ] A "Report a problem" button in the app that opens a GitHub issue with the useful details filled in, for you to
      check before sending

## Tests
    python3 -m unittest discover tests

## Licence
The code is [MIT](LICENSE). The character artwork is not: see [ARTWORK.md](ARTWORK.md).

Made by BoostNet Creations, with a lot of help from Claude.
Unofficial: not made, approved or supported by Logitech or Dolby.
