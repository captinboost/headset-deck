"""Gathers what's useful in a problem report. Nothing is sent from here: the
user sees it all, can change it, and sends it from their own browser."""
import collections
import getpass
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlencode

from . import __version__

ISSUES = "https://github.com/captinboost/headset-deck/issues/new"
LIMIT = 6000  # GitHub refuses much longer addresses
errors = collections.deque(maxlen=5)


def scrub(text):
    """Without the user's name, home folder, or device names (they can hold serial numbers)."""
    text = str(text).replace(str(Path.home()), "~")
    text = re.sub(r"\b(alsa|bluez)_(input|output|card)\.[^\s'\",]+", r"\1_\2.(device)", text)
    user = getpass.getuser()
    return re.sub(rf"\b{re.escape(user)}\b", "(user)", text) if len(user) > 2 else text


def note(error):
    """Remember an error for the next report."""
    text = scrub(error).strip()[:600]
    if text and text not in errors:
        errors.append(text)


def _first(*cmd):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    found = re.findall(r"\d+\.\d+[.\w]*", out)
    return found[-1] if found else ""


def _distro():
    try:
        return platform.freedesktop_os_release().get("PRETTY_NAME", "")
    except OSError:
        return ""


def usb_headsets(root=Path("/sys/bus/usb/devices")):
    """Logitech USB devices: product name and ID, never the serial number."""
    out = []
    for d in sorted(root.glob("*")):
        try:
            if (d / "idVendor").read_text().strip().lower() == "046d":
                name = (d / "product").read_text().strip() if (d / "product").exists() else "unnamed"
                out.append(f"{name} (046d:{(d / 'idProduct').read_text().strip()})")
        except OSError:
            pass
    return out


def details(headset=None, mode="", colors=False):
    from PySide6 import __version__ as qt
    can = sorted(c.removeprefix("CAP_").lower().replace("_", " ") for c in (headset or {}).get("can", ()))
    rows = [("Headset Deck", __version__), ("Distro", _distro()),
            ("Desktop", " ".join(filter(None, (os.environ.get("XDG_CURRENT_DESKTOP"),
                                               os.environ.get("XDG_SESSION_TYPE"))))),
            ("PipeWire", _first("pipewire", "--version")), ("WirePlumber", _first("wireplumber", "--version")),
            ("Python / PySide6", f"{platform.python_version()} / {qt}"),
            ("Logitech USB devices", ", ".join(usb_headsets())), ("Headset", (headset or {}).get("name", "")),
            ("HeadsetControl", (", ".join(can) or "no headset found") if shutil.which("headsetcontrol")
             else "not installed"),
            ("Colour lights", "yes" if colors else "no"), ("Mode", mode)]
    text = "\n".join(f"{k}: {scrub(v) or 'unknown'}" for k, v in rows)
    return text + ("\n\nRecent errors:\n" + "\n".join(errors) if errors else "")


def body(story, info):
    return f"### What happened\n{story.strip() or '(not filled in)'}\n\n### Details\n```\n{info.strip()}\n```\n"


def link(story, info):
    lines = story.strip().splitlines()
    title = lines[0][:80] if lines else "Problem report"
    while True:
        url = ISSUES + "?" + urlencode({"title": title, "body": body(story, info)})
        if len(url) <= LIMIT:
            return url
        cut = max(20, (len(url) - LIMIT) // 3)
        if len(info) >= len(story):
            info = info[:-cut]
        else:
            story = story[:-cut]
