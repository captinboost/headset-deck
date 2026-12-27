"""Sound processing: writes a PipeWire filter chain and adjusts it live.

The chain runs in PipeWire's own filter-chain.service, so the sound keeps
working when the app is closed. HEADSET_DECK_* variables exist for the tests.
"""
import cmath
import json
import math
import os
import random
import struct
import subprocess
import tempfile
import time
import wave
from pathlib import Path

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
CONF = Path(os.environ.get("HEADSET_DECK_CONF")
            or CONFIG / "pipewire/filter-chain.conf.d/headset-sound.conf")
SETTINGS = Path(os.environ.get("HEADSET_DECK_SETTINGS") or CONFIG / "headset-deck/settings.json")
AUTOSTART = Path(os.environ.get("HEADSET_DECK_AUTOSTART") or CONFIG / "autostart/headset-deck.desktop")
PREFIX = os.environ.get("HEADSET_DECK_PREFIX", "headset")
SERVICE = os.environ.get("HEADSET_DECK_SERVICE", "filter-chain.service")
STEREO, SURROUND, MIC, HEAR = (PREFIX + x for x in ("_stereo", "_71", "_mic", "_hear"))
# How each surround speaker sounds at each ear: MIT's KEMAR measurements, left
# then right for every entry of ANGLES. PipeWire can read the original (SOFA)
# file itself, but that needs parts some distros don't have. The samples are
# upside down: the crossover needs one half flipped, and PipeWire 1.6.2 turns a
# negative mixer gain into silence.
HRIR = Path(__file__).resolve().with_name("hrir.wav")


def _plugin(*names):
    """A PipeWire plugin. Distros keep them in lib, lib64 or a folder per processor type."""
    for name in names:
        for pattern in ("lib/", "lib64/", "lib/*-linux-gnu*/"):
            for path in sorted(Path("/usr").glob(pattern + name)):
                return path
    return Path("/nonexistent") / names[0]


NOISE = _plugin("spa-0.2/aec/libspa-aec-webrtc.so")

def has_surround():
    return HRIR.exists()

LOWEST, HIGHEST = -12, 9
TONES = {"bass": ("bq_lowshelf", 110.0, 0.7),
         "voice": ("bq_peaking", 2500.0, 0.8),
         "treble": ("bq_highshelf", 6000.0, 0.7)}
BANDS = [25, 40, 63, 100, 150, 230, 350, 530, 800, 1200, 1900, 2900, 4500, 6800, 10500, 16000]
BAND_Q, BAND_RANGE = 2.0, 12
MASTER_LOW, MASTER_HIGH = -24, 12
HEADER = "# Written by Headset Deck, layout 5"
PRESETS = {
    "Big bass": {"bass": 9, "voice": 0, "treble": -2},
    "Warm": {"bass": 6, "voice": 0, "treble": 0},
    "Soft": {"bass": 6, "voice": 0, "treble": -6},
    "Voices": {"bass": -2, "voice": 4, "treble": 0},
    "Flat": {"bass": 0, "voice": 0, "treble": 0},
}
MIC_PRESETS = {
    "Flat": [0] * 16,
    "Clear voice": [-12, -12, -9, -4, -1, 0, -2, -2, 0, 1, 2, 3, 3, 2, 1, 0],
    "Radio voice": [-12, -9, -2, 3, 4, 2, -1, -3, -2, 0, 1, 3, 3, 1, 0, 0],
    "Cut rumble": [-12, -12, -12, -8, -3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
}
# What gives a voice back the loudness each of those takes away, in dB.
MIC_MAKEUP = {"Flat": 0, "Clear voice": 6, "Radio voice": 3, "Cut rumble": 2}
# Measured 7.1 tuning: crossover Hz, level above and below it, and filters that
# take out the 3 kHz spike in the head measurements.
CROSSOVER, HIGH, LOW = 200.0, 2.7, 1.6
CORRECTION = [("bq_peaking", 2900.0, 1.0, -13.0), ("bq_highshelf", 1800.0, 0.7, -5.0)]
CHANNELS = ["FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR"]
ANGLES = {"FL": 30, "FR": 330, "FC": 0, "RL": 150, "RR": 210, "SL": 90, "SR": 270}
SPEAKERS = [("FL", "Front left"), ("FC", "Centre"), ("FR", "Front right"), ("SR", "Right side"),
            ("RR", "Back right"), ("RL", "Back left"), ("SL", "Left side")]


class EngineError(Exception):
    pass


def run(*cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15,
                           env={**os.environ, "LC_ALL": "C.UTF-8"})
    except (OSError, subprocess.TimeoutExpired) as e:
        raise EngineError(f"{cmd[0]}: {e}") from e
    if r.returncode:
        raise EngineError(f"{cmd[0]}: {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout


# ---- settings

def load_settings():
    s = {"tone": dict(PRESETS["Warm"]), "eq": [0] * len(BANDS), "eq_on": True, "master": 0, "auto": True, "target": None, "mic": None, "mic_clean": False, "mic_even": False,
         "mic_eq": [0] * len(BANDS), "mic_eq_on": False, "mic_master": 0, "lights": None, "sidetone": None, "tray": False,
         "saved": {"sound": {}, "mic": {}}}
    saved = _read_json(SETTINGS)
    if saved is None and SETTINGS.exists():  # damaged: use the newest good backup
        saved = next((b for b in map(_read_json, backups()) if b), None)
    if saved:
        s.update({k: v for k, v in saved.items() if k in s})
    s["tone"], s["eq"] = clean_tone(s["tone"]), clean_eq(s["eq"])
    s["master"], s["mic_eq"] = clean_master(s["master"]), clean_eq(s["mic_eq"])
    s["mic_master"] = clean_master(s["mic_master"])
    s["saved"] = clean_saved(s["saved"])
    return s


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def _read_json(path):
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def backups():
    """Earlier settings files, newest first."""
    return sorted((SETTINGS.parent / "backups").glob("settings-*.json"), reverse=True)


def back_up(gap=0):
    """Keep a copy of the settings on disk, unless one was made in the last
    gap seconds or nothing changed. The newest 30 are kept."""
    old = backups()
    try:
        now = SETTINGS.read_text()
        if old and (time.time() - old[0].stat().st_mtime < gap or old[0].read_text() == now):
            return
    except OSError:
        return
    write(SETTINGS.parent / "backups" / time.strftime("settings-%Y%m%d-%H%M%S.json"), now)
    for path in backups()[30:]:
        path.unlink()


def restore(path):
    """Go back to a backup, keeping a copy of the settings it replaces."""
    data = path.read_text()
    json.loads(data)
    back_up()
    write(SETTINGS, data)


def save_settings(s):
    back_up(gap=600)
    write(SETTINGS, json.dumps(s, indent=1))


def sound_preset(s, surround):
    return {"tone": dict(s["tone"]), "eq": list(s["eq"]), "eq_on": bool(s["eq_on"]), "master": s["master"],
            "surround": surround}


def mic_preset(s):
    return {"mic_eq": list(s["mic_eq"]), "mic_eq_on": bool(s["mic_eq_on"]), "mic_master": s["mic_master"],
            "mic_clean": bool(s["mic_clean"])}


def clean_saved(saved):
    out = {"sound": {}, "mic": {}}
    for kind in out:
        items = saved.get(kind) if isinstance(saved, dict) else None
        for name, p in (items.items() if isinstance(items, dict) else ()):
            if not isinstance(p, dict):
                continue
            if kind == "sound":
                out[kind][name] = {"tone": clean_tone(p.get("tone")), "eq": clean_eq(p.get("eq")),
                                   "eq_on": bool(p.get("eq_on", True)), "master": clean_master(p.get("master")),
                                   "surround": p.get("surround") if isinstance(p.get("surround"), bool) else None}
            else:
                out[kind][name] = {"mic_eq": clean_eq(p.get("mic_eq")), "mic_eq_on": bool(p.get("mic_eq_on")),
                                   "mic_master": clean_master(p.get("mic_master")),
                                   "mic_clean": bool(p.get("mic_clean"))}
    return out


def starts_at_login():
    return AUTOSTART.exists()


def set_start_at_login(on, program):
    if not on:
        AUTOSTART.unlink(missing_ok=True)
        return
    quoted = "".join("\\" + c if c in '"`$\\' else c for c in str(program)).replace("\\", "\\\\").replace("%", "%%")
    write(AUTOSTART, "[Desktop Entry]\nType=Application\nName=Headset Deck\nIcon=headset-deck\n"
                     f'Exec="{quoted}" --hidden\n')


def clean_tone(tone):
    out = {}
    for k in TONES:
        v = tone.get(k, 0) if isinstance(tone, dict) else 0
        v = v if isinstance(v, (int, float)) and math.isfinite(v) else 0
        out[k] = max(LOWEST, min(HIGHEST, v))
    return out


def clean_eq(eq):
    if not isinstance(eq, list) or len(eq) != len(BANDS):
        return [0] * len(BANDS)
    return [max(-BAND_RANGE, min(BAND_RANGE, v)) if isinstance(v, (int, float)) and math.isfinite(v) else 0
            for v in eq]


def clean_master(v):
    return max(MASTER_LOW, min(MASTER_HIGH, v)) if isinstance(v, (int, float)) and math.isfinite(v) else 0


def filters(tone, eq):
    """Every tone filter in order: (name, kind, Hz, Q, dB)."""
    return ([(t, *TONES[t], float(tone[t])) for t in TONES]
            + [(f"eq{i}_", "bq_peaking", float(f), BAND_Q, float(g)) for i, (f, g) in enumerate(zip(BANDS, eq))])


def response(chain, freq, rate=48000):
    """Total gain in dB at one frequency (standard "audio EQ cookbook" filters)."""
    w = 2 * math.pi * freq / rate
    z, total = cmath.exp(-1j * w), 0.0
    for _, kind, f, q, gain in chain:
        if not gain:
            continue
        a, w0 = 10 ** (gain / 40), 2 * math.pi * f / rate
        c, alpha = math.cos(w0), math.sin(w0) / (2 * q)
        if kind == "bq_peaking":
            num, den = (1 + alpha * a, -2 * c, 1 - alpha * a), (1 + alpha / a, -2 * c, 1 - alpha / a)
        else:
            d, r = (1 if kind == "bq_lowshelf" else -1), 2 * math.sqrt(a) * alpha
            num = (a * (a + 1 - d * (a - 1) * c + r), d * 2 * a * (a - 1 - d * (a + 1) * c),
                   a * (a + 1 - d * (a - 1) * c - r))
            den = (a + 1 + d * (a - 1) * c + r, -d * 2 * (a - 1 + d * (a + 1) * c),
                   a + 1 + d * (a - 1) * c - r)
        h = (num[0] + num[1] * z + num[2] * z * z) / (den[0] + den[1] * z + den[2] * z * z)
        total += 20 * math.log10(abs(h))
    return total


def headroom(tone, eq, master=0, surround=False):
    """Level applied before the filters so boosts don't distort.

    At least 9 dB down, so changing tone hardly moves the volume, and more once
    boosts need it. Loud music overshoots its boost a little, and stereo spread
    over 7.1 measured 6 dB hotter than the original, so both get a margin.
    """
    chain = filters(tone, eq)
    boost = max(0, *(response(chain, 20 * 1000 ** (i / 150)) for i in range(151)))
    cut = max(HIGHEST + 2, boost + 7) if surround else max(HIGHEST, boost + 2)
    return round(10 ** ((master - cut) / 20), 5)


def preset_name(tone):
    return next((n for n, p in PRESETS.items() if p == tone), None)


# ---- PipeWire config

def _node(kind, name, label, control=None, config=None):
    def table(d):
        return "{ " + " ".join(f"{json.dumps(k)} = {json.dumps(v)}" for k, v in d.items()) + " }"
    extra = (f" config = {table(config)}" if config else "") + (f" control = {table(control)}" if control else "")
    return f"{{ type = {kind} name = {name} label = {label}{extra} }}"


def _biquad(name, kind, freq, q, gain=0.0):
    return _node("builtin", name, kind, {"Freq": freq, "Q": q, "Gain": float(gain)})


def _link(a, b):
    return f'{{ output = "{a}" input = "{b}" }}'


def _tone_chain(side, tone, eq, level):
    chain = filters(tone, eq)
    names = ["pre" + side] + [f[0] + side for f in chain]
    nodes = [_node("builtin", names[0], "linear", {"Mult": level, "Add": 0.0})]
    nodes += [_biquad(name + side, *rest) for name, *rest in chain]
    return nodes, [_link(f"{a}:Out", f"{b}:In") for a, b in zip(names, names[1:])]


def _module(name, title, nodes, links, inputs, channels, target):
    def lines(items):
        return "\n    " + "\n    ".join(items) + "\n  "
    ins = " ".join(f'"{i}:In"' for i in inputs)
    return f"""{{ name = libpipewire-module-filter-chain flags = [ nofail ] args = {{
  node.description = "{title}" media.name = "{title}"
  filter.graph = {{
  nodes = [{lines(nodes)}]
  links = [{lines(links)}]
  inputs = [ {ins} ] outputs = [ "eq{len(BANDS) - 1}_L:Out" "eq{len(BANDS) - 1}_R:Out" ] }}
  capture.props = {{ node.name = "{name}" media.class = Audio/Sink
    audio.channels = {len(channels)} audio.position = [ {" ".join(channels)} ] }}
  playback.props = {{ node.name = "{name}_out" node.passive = true target.object = {json.dumps(target)}
    node.dont-fallback = true node.linger = true stream.dont-remix = true
    audio.channels = 2 audio.position = [ FL FR ] }}
}} }}
"""


def voice(s):
    """What to do to the mic, or None to leave it alone."""
    clean, even = (bool(s[k]) and NOISE.exists() for k in ("mic_clean", "mic_even"))
    if not s["mic"] or not (clean or even or s["mic_eq_on"]):
        return None
    return {"mic": s["mic"], "clean": clean, "even": even, "eq": list(s["mic_eq"]) if s["mic_eq_on"] else None,
            "master": s["mic_master"]}


def built_in_mic(mic, target):
    """True when the mic is part of the headset itself. Only that one can use
    the headset's own sidetone."""
    def device(name):
        return (name or "").partition(".")[2].rpartition(".")[0]
    return device(mic) == device(target) and device(mic).startswith("usb-")


def hear(s):
    """How to play a separate mic back into the headset, or None when the
    headset does it itself or it's off."""
    if not s["sidetone"] or not s["mic"] or not s["target"] or built_in_mic(s["mic"], s["target"]):
        return None
    return {"mic": s["mic"], "level": round((max(0, min(100, s["sidetone"])) / 100) ** 2, 5)}


def _hear_module(h, target):
    """Straight from the mic to the headset. A small buffer keeps the delay
    down, as hearing yourself late is off-putting."""
    nodes = [_node("builtin", "in", "copy")]
    nodes += [_node("builtin", "level" + side, "linear", {"Mult": h["level"], "Add": 0.0}) for side in "LR"]
    text = "\n    ".join(nodes), "\n    ".join(_link("in:Out", f"level{side}:In") for side in "LR")
    return f"""{{ name = libpipewire-module-filter-chain flags = [ nofail ] args = {{
  node.description = "Hear yourself" media.name = "Hear yourself"
  audio.rate = 48000
  filter.graph = {{ nodes = [
    {text[0]}
  ] links = [
    {text[1]}
  ] inputs = [ "in:In" ] outputs = [ "levelL:Out" "levelR:Out" ] }}
  capture.props = {{ node.name = "{HEAR}" target.object = {json.dumps(h["mic"])} node.latency = 256/48000
    node.dont-fallback = true node.linger = true audio.channels = 1 audio.position = [ MONO ] }}
  playback.props = {{ node.name = "{HEAR}_out" target.object = {json.dumps(target)} node.latency = 256/48000
    node.dont-fallback = true node.linger = true audio.channels = 2 audio.position = [ FL FR ] }}
}} }}
"""


def _voice_eq(v):
    """Filters and starting level for the mic. Level drops only as far as the boosts need."""
    chain = filters(dict.fromkeys(TONES, 0), clean_eq(v["eq"]))[len(TONES):]
    boost = max(0, *(response(chain, 20 * 1000 ** (i / 150)) for i in range(151)))
    return chain, round(10 ** ((clean_master(v["master"]) - boost) / 20), 5)


def _mic_eq_module(v, source, name):
    chain, level = _voice_eq(v)
    names = ["preM"] + [f[0] + "M" for f in chain]
    nodes = [_node("builtin", "preM", "linear", {"Mult": level, "Add": 0.0})]
    nodes += [_biquad(name + "M", *rest) for name, *rest in chain]
    text = "\n    ".join(nodes), "\n    ".join(_link(f"{a}:Out", f"{b}:In") for a, b in zip(names, names[1:]))
    return f"""{{ name = libpipewire-module-filter-chain flags = [ nofail ] args = {{
  node.description = "Headset Mic (EQ)" media.name = "Headset Mic (EQ)"
  audio.rate = 48000 audio.channels = 1 audio.position = [ MONO ]
  filter.graph = {{ nodes = [
    {text[0]}
  ] links = [
    {text[1]}
  ] }}
  capture.props = {{ node.name = "{MIC}_eq" node.passive = true target.object = {json.dumps(source)}
    node.dont-fallback = true node.linger = true }}
  playback.props = {{ node.name = "{name}" media.class = Audio/Source }}
}} }}
"""


def _mic_module(mic, name, title, clean, even):
    """A second microphone with less background noise, an automatic level, or
    both. The automatic level also stops it clipping. PipeWire keeps
    the real one open while this is loaded, so it is only added when wanted."""
    return f"""{{ name = libpipewire-module-echo-cancel flags = [ nofail ] args = {{
  library.name = "aec/libspa-aec-webrtc" monitor.mode = true
  audio.rate = 48000 audio.channels = 1 audio.position = [ MONO ]
  aec.args = {{ webrtc.noise_suppression = {str(clean).lower()} webrtc.high_pass_filter = true webrtc.gain_control = {str(even).lower()} }}
  capture.props = {{ node.name = "{name}_in" node.passive = true target.object = {json.dumps(mic)}
    node.dont-fallback = true node.linger = true }}
  sink.props = {{ node.name = "{name}_echo" node.passive = true }}
  source.props = {{ node.name = "{name}" node.description = "{title}" }}
}} }}
"""


def devices(target, v, h=None):
    """The parts of a config that need a reload when they change."""
    return [target, v and [v["mic"], v["clean"], v["eq"] is not None] + ([True] if v["even"] else [])] + ([h["mic"]] if h else [])


def build_config(tone, eq, master, target, v=None, h=None, surround=None):
    """v: mic processing from voice(), h: from hear(). Either can be None."""
    tone, eq, master = clean_tone(tone), clean_eq(eq), clean_master(master)

    def both_sides(level):
        parts = [_tone_chain(side, tone, eq, level) for side in "LR"]
        return [n for p in parts for n in p[0]], [l for p in parts for l in p[1]]
    nodes, links = both_sides(headroom(tone, eq, master))
    out = _module(STEREO, "Headset Stereo", nodes, links, ["preL", "preR"], ["FL", "FR"], target)
    if has_surround() if surround is None else surround:
        nodes, links = both_sides(headroom(tone, eq, master, True))
        # Head measurements have almost no bass, so everything under the
        # crossover goes around them.
        for k, ch in enumerate(ANGLES, 1):
            nodes.append(_node("builtin", "in" + ch, "copy"))
            for side, s in enumerate("LR"):
                nodes.append(_node("builtin", f"ear{ch}{s}", "convolver", None,
                                   {"filename": str(HRIR), "channel": 2 * k - 2 + side}))
                links += [_link(f"in{ch}:Out", f"ear{ch}{s}:In"), _link(f"ear{ch}{s}:Out", f"mix{s}:In {k}")]
            links += [_link(f"in{ch}:Out", f"low{s}:In {k}") for s in "LR" if ch[-1] in (s, "C")]
        nodes.append(_biquad("lfe", "bq_lowpass", 120.0, 0.7))
        gains = {f"Gain {k}": 0.5 for k in range(1, 9)}
        for s in "LR":
            nodes += [_node("builtin", "mix" + s, "mixer", gains), _node("builtin", "low" + s, "mixer", gains),
                      _biquad("lp" + s, "bq_lowpass", CROSSOVER, 0.5),
                      _biquad("hp" + s, "bq_highpass", CROSSOVER, 0.5),
                      _node("builtin", "sum" + s, "mixer", {"Gain 1": HIGH, "Gain 2": LOW})]
            nodes += [_biquad(f"fix{i}{s}", *f) for i, f in enumerate(CORRECTION)]
            path = ["mix" + s, "hp" + s] + [f"fix{i}{s}" for i in range(len(CORRECTION))]
            links += [_link(f"{a}:Out", f"{b}:In") for a, b in zip(path, path[1:])]
            links += [_link(f"{path[-1]}:Out", f"sum{s}:In 1"), _link("lfe:Out", f"low{s}:In 8"),
                      _link(f"low{s}:Out", f"lp{s}:In"), _link(f"lp{s}:Out", f"sum{s}:In 2"),
                      _link(f"sum{s}:Out", f"pre{s}:In")]
        inputs = ["lfe" if c == "LFE" else "in" + c for c in CHANNELS]
        out += _module(SURROUND, "Headset 7.1 Surround", nodes, links, inputs, CHANNELS, target)
    if v:
        source, eq = v["mic"], v["eq"] is not None
        if v["even"]:  # the level goes last, so it evens out what the equaliser does
            if eq:
                out += _mic_eq_module(v, source, MIC + "_shaped")
                source = MIC + "_shaped"
            out += _mic_module(source, MIC, "Headset Mic (auto level)", v["clean"], True)
        else:
            if v["clean"]:
                out += _mic_module(source, MIC + "_clean" if eq else MIC,
                                   "Headset Mic (before EQ)" if eq else "Headset Mic (less noise)", True, False)
                source = MIC + "_clean"
            if eq:
                out += _mic_eq_module(v, source, MIC)
    if h:
        out += _hear_module(h, target)
    return f"{HEADER}: changes made here will be replaced.\n# {json.dumps(devices(target, v, h))}\ncontext.modules = [\n{out}]\n"


# ---- talking to the running sound system

def sinks():
    """Real outputs, best headset guess first."""
    out = []
    for s in json.loads(run("pactl", "-f", "json", "list", "sinks")):
        p = s.get("properties", {})
        if s["name"] in (STEREO, SURROUND):
            continue
        text = " ".join([s["name"], s.get("description", ""), p.get("device.form_factor", "")]).lower()
        vol = max((int(v["value_percent"].rstrip("%")) for v in s.get("volume", {}).values()), default=0)
        out.append({"name": s["name"], "title": s.get("description") or s["name"], "volume": vol,
                    "headset": any(w in text for w in ("headset", "headphone"))})
    return sorted(out, key=lambda s: not s["headset"])


def mics():
    """Real microphones, best headset guess first."""
    out = []
    for s in json.loads(run("pactl", "-f", "json", "list", "sources")):
        p = s.get("properties", {})
        if p.get("device.class") == "monitor" or s["name"].endswith(".monitor") or s["name"].startswith(MIC):
            continue
        text = " ".join([s["name"], s.get("description", ""), p.get("device.form_factor", "")]).lower()
        vol = max((int(v["value_percent"].rstrip("%")) for v in s.get("volume", {}).values()), default=0)
        out.append({"name": s["name"], "title": s.get("description") or s["name"], "volume": vol,
                    "mute": bool(s.get("mute")), "headset": "headset" in text})
    return sorted(out, key=lambda s: not s["headset"])


def node_ids():
    ids = {}
    for o in json.loads(run("pw-dump")):
        name = ((o.get("info") or {}).get("props") or {}).get("node.name")
        if name in (STEREO, SURROUND, MIC, MIC + "_eq", HEAR):
            ids[name] = o["id"]
    return ids


def set_tone(tone, eq, master, target, v=None, h=None):
    """Save the tone and apply it without interrupting the sound."""
    tone, eq, master = clean_tone(tone), clean_eq(eq), clean_master(master)
    write(CONF, build_config(tone, eq, master, target, v, h))
    params = []
    for s in "LR":
        params += [x for f in filters(tone, eq) for x in (f"{f[0]}{s}:Gain", f[4])]
    for name, i in node_ids().items():
        if name == MIC:
            continue
        if name == MIC + "_eq":
            if v and v["eq"] is not None:
                chain, level = _voice_eq(v)
                values = ["preM:Mult", level] + [x for f in chain for x in (f[0] + "M:Gain", f[4])]
                run("pw-cli", "s", str(i), "Props", json.dumps({"params": values}))
            continue
        if name == HEAR:
            if h:
                values = ["levelL:Mult", h["level"], "levelR:Mult", h["level"]]
                run("pw-cli", "s", str(i), "Props", json.dumps({"params": values}))
            continue
        level = headroom(tone, eq, master, name == SURROUND)
        run("pw-cli", "s", str(i), "Props", json.dumps({"params": ["preL:Mult", level, "preR:Mult", level] + params}))


def _muted(target):
    return "yes" in run("pactl", "get-sink-mute", target)


def _playing(target):
    return any(s["name"] == target and s.get("state") == "RUNNING"
               for s in json.loads(run("pactl", "-f", "json", "list", "sinks")))


def _set_mute(target, on, patience=3.0):
    """Mute or unmute and wait until it shows, as an unmute sent before the
    mute has registered is ignored. True once it is confirmed."""
    end = time.monotonic() + patience
    while True:
        run("pactl", "set-sink-mute", target, "1" if on else "0")
        if _muted(target) == on:
            return True
        if time.monotonic() > end:
            return False
        time.sleep(0.1)


def start(tone, eq, master, target, v=None, h=None):
    """(Re)load the filter chain. Needed at first run and when the output changes."""
    default, source = get_default(), get_default_mic()
    write(CONF, build_config(tone, eq, master, target, v, h))
    run("systemctl", "--user", "enable", SERVICE)
    # While the chain reloads, sound falls back to the bare headset, which is
    # louder. Mute that moment, but only if something is playing: PipeWire 1.4
    # holds back a mute on an idle output and applies it later, for good.
    try:
        muted = _muted(target) or not _playing(target)  # nothing to hide
    except EngineError:  # headset unplugged
        muted = True
    try:
        sure = muted or _set_mute(target, True)
        run("systemctl", "--user", "restart", SERVICE)
        wanted = {STEREO, MIC} if v else {STEREO}
        for _ in range(50):
            if wanted <= node_ids().keys():
                break
            time.sleep(0.1)
        else:
            raise EngineError("The sound processing didn't start.")
        if default in (STEREO, SURROUND):
            run("pactl", "set-default-sink", default)
        time.sleep(0.3)
        if source == MIC and v:
            run("pactl", "set-default-source", MIC)
    finally:
        if not muted:
            _set_mute(target, False)
            if not sure:  # the mute may still turn up late
                time.sleep(2)
                _set_mute(target, False)


def config_devices():
    """What devices() gave for the config on disk, or None if this version did not write it."""
    try:
        text = CONF.read_text()
    except OSError:
        return None
    if not text.startswith(HEADER + ":"):
        return None
    try:
        return json.loads(text.splitlines()[1][2:])
    except (IndexError, ValueError):
        return None


def get_default():
    return run("pactl", "get-default-sink").strip()


def set_default(name):
    run("pactl", "set-default-sink", name)


def get_default_mic():
    return run("pactl", "get-default-source").strip()


def set_default_mic(name):
    run("pactl", "set-default-source", name)


def set_mic_volume(mic, percent):
    run("pactl", "set-source-volume", mic, f"{max(0, min(150, int(percent)))}%")


def set_mic_mute(mic, mute):
    run("pactl", "set-source-mute", mic, "1" if mute else "0")


def record(source, path, seconds=4):
    """A short recording for the mic test."""
    with open(path, "wb") as f:
        p = subprocess.Popen(["parec", "-d", source, "--rate=48000", "--channels=1", "--format=s16le",
                              "--latency-msec=30", "--client-name=Headset Deck", "--stream-name=Mic test"], stdout=f)
        time.sleep(seconds)
        p.terminate()
        p.wait(5)


def play_recording(path):
    run("pw-cat", "-p", "--raw", "--rate=48000", "--channels=1", "--format=s16", "--target", STEREO, path)


def set_volume(target, percent):
    run("pactl", "set-sink-volume", target, f"{max(0, min(100, int(percent)))}%")


def play_speaker(channel):
    """Two short bursts of soft noise from one 7.1 position."""
    rate, rng, last, frames = 48000, random.Random(1), 0.0, bytearray()
    index = CHANNELS.index(channel)
    for n in range(int(rate * 0.9)):
        t = n / rate % 0.45
        last += 0.25 * (rng.uniform(-1, 1) - last)
        level = math.sin(math.pi * t / 0.3) if t < 0.3 else 0.0
        frames += struct.pack("<8h", *[int(9000 * last * level) if c == index else 0 for c in range(8)])
    with tempfile.NamedTemporaryFile(suffix=".wav") as f:
        with wave.open(f.name, "wb") as w:
            w.setnchannels(8)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(bytes(frames))
        run("pw-cat", "-p", "--target", SURROUND, "--channel-map", ",".join(CHANNELS), f.name)
