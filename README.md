# Headset Deck
**By BoostNet Creations.** The Logitech headset app for Linux, because Logitech won't make you one.

![Headset Deck's equaliser](screenshots/equaliser.png)

Tone controls, a 16-band equaliser, virtual 7.1 and device controls for headsets on Linux.
An early version. If you try it with a headset that isn't listed here, please open an issue to say what works and what
doesn't.

| Headset | Tried on | Result |
|---|---|---|
| Logitech G933 | CachyOS, KDE Plasma | Everything works, lights included |
| Logitech G Pro X 2 | Arch, keyboard-driven desktop | Everything works (it has no RGB lights) |

- **Any headset:** bass, voices and treble, 16-band EQ, virtual 7.1, volume,
  and a live graph with a clipping warning.
- **Named presets** for sound and mic, with automatic backups of your settings.
- **Any mic:** volume, mute, 16-band EQ, noise reduction, automatic voice level, level graph and a record-and-play-back test.
- **Logitech G933, G935, G633, G635 and G733:** light colours, breathe, flash, colour cycle and lights that follow the sound
  (only tried on a real G933).
- **Headsets that [HeadsetControl](https://github.com/Sapd/HeadsetControl) supports:** battery, lights, sidetone.
- **Any other mic:** choose it on the Mic tab and *Hear yourself* works with that one too, done by your PC.

The sound runs in PipeWire's own `filter-chain` service, so it keeps working with the app closed.
The 7.1 mode is a virtual surround effect. It isn't Dolby or DTS.
It uses the KEMAR ear measurements by Bill Gardner and Keith Martin of the MIT Media Lab.

## Install
1. Download `Headset-Deck-Installer.run` from the [latest release](https://github.com/captinboost/headset-deck/releases/latest).
2. Save anything you're working on. **On Arch and its relatives, the installer updates your whole system** if it needs to
   add packages, so expect a lot of downloads. Most of them are your normal system updates, not Headset Deck.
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

Besides the two PCs above, these were clean test systems with a pretend headset, running 0.8.2: installing, the window on Wayland, the
equaliser, 7.1, updating and removing all worked. Ubuntu 24.04, Linux Mint 22 and Debian 12 are too old, as they don't
have PySide6. Read-only systems such as Bazzite and Silverblue aren't supported yet.

Your PC must use PipeWire for sound, not PulseAudio. HeadsetControl, for battery level and sidetone, is optional.

## Hyprland, Sway, i3 and similar
Open it from your launcher or with `~/.local/bin/headset-deck`. Your sound settings load without the app.
These desktops often ignore the "Start in the tray when I log in" tick box, and the tray needs a bar that has one.
To start the app with the desktop, add `~/.local/bin/headset-deck --hidden` to its config. If there's no tray, the
window opens after about 30 seconds instead.

## Something not working?
Click **Report a problem** in the app. It opens a GitHub issue in your browser with the useful details filled in. You can
see and change everything first, and nothing is sent until you submit it there. It needs a free GitHub account.

## Tests
    python3 -m unittest discover tests

## Licence
The code is [MIT](LICENSE). The character artwork is not: see [ARTWORK.md](ARTWORK.md).

Made by BoostNet Creations, with a lot of help from Claude.
Unofficial: not made, approved or supported by Logitech or Dolby.
