"""Battery, lights and sidetone, through the HeadsetControl command."""
import json
import shutil
import subprocess


def _call(*args):
    if not shutil.which("headsetcontrol"):
        return None
    try:
        r = subprocess.run(["headsetcontrol", "-o", "json", *args], capture_output=True, text=True, timeout=10)
        return json.loads(r.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def parse(data):
    devices = (data or {}).get("devices") or []
    if not devices:
        return None
    d = devices[0]
    b = d.get("battery") or {}
    level = b.get("level")
    return {"name": d.get("product") or d.get("device") or "Headset",
            "can": set(d.get("capabilities") or []),
            "battery": level if isinstance(level, int) and level >= 0 and b.get("status") != "BATTERY_UNAVAILABLE" else None,
            "charging": b.get("status") == "BATTERY_CHARGING",
            "minutes": b.get("time_to_empty_min")}


def status():
    return parse(_call())


def _set(*args):
    data = _call(*args)
    actions = [a for d in (data or {}).get("devices") or [] for a in [d.get("status")]]
    if not actions or "failure" in actions:
        raise RuntimeError("The headset didn't answer. Is it switched on?")


def set_lights(on):
    _set("-l", "1" if on else "0")


def set_sidetone(percent):
    _set("-s", str(round(percent * 128 / 100)))
