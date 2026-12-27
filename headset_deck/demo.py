"""A made-up helicopter that circles the listener in 7.1. No recording involved."""
import subprocess
import tempfile
import wave

import numpy as np

from .engine import ANGLES, CHANNELS, SURROUND, EngineError

RATE, LAPS, LAP = 48000, 2, 8.0
# Clockwise from the front, in degrees.
RING = sorted(((360 - a) % 360, c) for c, a in ANGLES.items())
PLACES = ["in front", "front right", "on your right", "behind, right", "behind you", "behind, left",
          "on your left", "front left"]


def place(seconds):
    return PLACES[round(seconds / LAP * 8) % 8]


def gains(angle):
    """How much of the sound each speaker gets (rows: CHANNELS) for each angle."""
    out = np.zeros((len(CHANNELS), len(angle)))
    for (a, first), (b, second) in zip(RING, RING[1:] + [(360, RING[0][1])]):
        here = (angle >= a) & (angle < b)
        part = (angle[here] - a) / (b - a) * np.pi / 2
        out[CHANNELS.index(first), here] = np.cos(part)
        out[CHANNELS.index(second), here] = np.sin(part)
    return out


def helicopter():
    """Samples, one row per moment and one column per channel."""
    n = int(RATE * LAP * LAPS)
    t = np.arange(n) / RATE
    rng = np.random.default_rng(7)

    def smooth(x, width):
        total = np.cumsum(np.concatenate((np.zeros(width), x)))
        return (total[width:] - total[:-width]) / width
    noise = rng.normal(size=n)
    beat = (t * 11.5) % 1.0  # blades passing overhead
    chop = np.exp(-beat * 7) * (1 - np.exp(-beat * 90))
    thump = chop * np.sin(2 * np.pi * 62 * t) + 0.5 * chop * np.sin(2 * np.pi * 97 * t)
    slap = chop * (smooth(noise, 14) - smooth(noise, 160)) * 5
    engine = sum(np.sin(2 * np.pi * f * t + f) / k for k, f in enumerate((118, 236, 355, 473, 1420), 2))
    wash = (noise - smooth(noise, 6)) * (0.05 + 0.12 * chop)
    sound = thump + 0.7 * slap + 0.10 * engine + 0.35 * wash
    sound = 0.85 * np.tanh(0.9 * sound / sound.std())  # squash the peaks so it's properly loud
    sound *= np.minimum(1, np.minimum(t / 0.8, (t[-1] - t) / 1.2))
    out = gains((t / LAP * 360) % 360) * sound
    out[CHANNELS.index("LFE")] = smooth(sound, 300) * 0.6
    return out.T


def play(stop):
    """Play it, ending early if the stop event is set."""
    with tempfile.NamedTemporaryFile(suffix=".wav") as f:
        with wave.open(f.name, "wb") as w:
            w.setnchannels(len(CHANNELS))
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes((helicopter() * 32767).astype("<i2").tobytes())
        try:
            p = subprocess.Popen(["pw-cat", "-p", "--target", SURROUND, "--channel-map", ",".join(CHANNELS), f.name],
                                 stderr=subprocess.PIPE, text=True)
        except OSError as e:
            raise EngineError(str(e)) from e
        while p.poll() is None:
            if stop.wait(0.1):
                p.terminate()
                p.wait(5)
                return
        if p.returncode:
            raise EngineError(p.stderr.read().strip()[:300])
