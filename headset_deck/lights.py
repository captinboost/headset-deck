"""Light colours on Logitech headsets (HID++ feature 0x8070).

Every call here can block for a moment, so the app runs them off its window's
thread, in the same queue as HeadsetControl: the two would otherwise read each
other's replies.
"""
import os
import select
import time
from pathlib import Path

PRODUCTS = {"0A5B", "0A5C", "0A87", "0A89", "0AB5", "0AFE"}  # G933, G633, G935, G635, G733 (two versions)
OFF, SOLID, CYCLE, BREATHE = 0x00, 0x01, 0x03, 0x0A
MODES = ["off", "solid", "breathe", "cycle", "flash", "sound"]
DEFAULTS = {"mode": None, "color": [0, 182, 255], "brightness": 100, "speed": 50}


def clean(s):
    """Settings from disk, made safe to use."""
    out = dict(DEFAULTS)
    if isinstance(s, dict):
        if s.get("mode") in MODES:
            out["mode"] = s["mode"]
        c = s.get("color")
        if isinstance(c, list) and len(c) == 3 and all(isinstance(v, int) and 0 <= v <= 255 for v in c):
            out["color"] = list(c)
        for k in ("brightness", "speed"):
            if isinstance(s.get(k), int):
                out[k] = max(0, min(100, s[k]))
    return out


def shade(color, amount):
    """The colour at 0-1 brightness, evened out for how eyes see dim light."""
    amount = max(0.0, min(1.0, amount)) ** 1.8
    return [round(c * amount) for c in color]


def _nodes():
    """The hidraw devices of headsets with colour lights."""
    for h in sorted(Path("/sys/class/hidraw").glob("*")):
        try:
            ids = (h / "device/uevent").read_text().upper()
        except OSError:
            continue
        if any(f"0000046D:0000{p}" in ids for p in PRODUCTS):
            yield h


def present():
    return any(True for _ in _nodes())


class Lamp:
    def __init__(self):
        self.fd, self.feature, self.zones = None, 0, []

    def connect(self):
        """True when a headset with colour lights is there."""
        if self.fd is not None:
            return True
        for h in _nodes():
            try:
                self.fd = os.open(f"/dev/{h.name}", os.O_RDWR)
                self.feature = self._ask(0, 0x00, 0x80, 0x70)[0]
                if self.feature:
                    for z in range(self._ask(self.feature, 0x00)[0]):
                        count = self._ask(self.feature, 0x10, z)[3]
                        found = {}
                        for e in range(count):
                            r = self._ask(self.feature, 0x20, z, e)
                            found[r[2] << 8 | r[3]] = e
                        self.zones.append((z, found))
                if self.zones:
                    return True
            except (OSError, IndexError):
                pass
            self.close()
        return False

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
        self.fd, self.zones = None, []

    def _write(self, index, call, *params):
        os.write(self.fd, bytes([0x11, 0xFF, index, call | 0x0D, *params]).ljust(20, b"\0"))

    def _replies(self, index, call, count, timeout):
        out, end = [], time.monotonic() + timeout
        while len(out) < count:
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                break
            r = os.read(self.fd, 64)
            if len(r) > 4 and r[0] == 0x11 and r[2] == index and r[3] == call | 0x0D:
                out.append(r[4:])
            elif len(r) > 5 and r[2] in (0xFF, 0x8F) and r[3] == index:
                raise OSError("the headset refused that light setting")
        return out

    def _ask(self, index, call, *params):
        self._write(index, call, *params)
        r = self._replies(index, call, 1, 1.0)
        if not r:
            raise OSError("the headset didn't answer")
        return r[0]

    def show(self, effect, color=(0, 0, 0), period=0):
        """Set every zone. Returns how many answered. Nothing is stored in the headset."""
        if not self.connect():
            raise RuntimeError("Can't find the headset's lights. Is it plugged in?")
        high, low = max(0, min(65535, int(period))).to_bytes(2, "big")
        params = {OFF: [0] * 10,
                  SOLID: [*color, 2],
                  BREATHE: [*color, high, low, 0, 100],
                  CYCLE: [0, 0, 0, 0, 0, high, low, 100]}[effect]
        try:
            zones = [(z, found[effect]) for z, found in self.zones if effect in found]
            for i, (z, e) in enumerate(zones):
                if i:
                    time.sleep(0.01)  # sent back to back, a G933 drops the second
                self._write(self.feature, 0x30, z, e, *params)
            return len(self._replies(self.feature, 0x30, len(zones), 0.4))
        except OSError as e:
            self.close()
            raise RuntimeError(f"Lights: {e}") from e
