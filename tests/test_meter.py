import unittest

import numpy as np

import safe  # noqa: F401  (must come first)
from headset_deck.engine import BANDS
from headset_deck.meter import SIZE, Analyser


def tone(freq, level):
    t = np.arange(SIZE * 2) / 48000
    return np.repeat((level * np.sin(2 * np.pi * freq * t)).astype(np.float32)[:, None], 2, 1).tobytes()


class Levels(unittest.TestCase):
    def test_tone_lands_in_its_band(self):
        for i, f in enumerate(BANDS):
            a = Analyser()
            a.feed(tone(f, 1.0))
            bands = a.bands()
            self.assertEqual(bands.index(max(bands)), i, f)
            self.assertAlmostEqual(max(bands), 0, delta=2.5, msg=str(f))

    def test_clipping(self):
        a = Analyser()
        a.feed(tone(440, 0.99))
        self.assertEqual(a.take()[1], 0)
        a.feed(tone(440, 1.3))
        peak, clipped = a.take()
        self.assertGreater(clipped, 0)
        self.assertAlmostEqual(peak[0], 1.3, places=2)
        self.assertEqual(a.take(), ([0.0, 0.0], 0))

    def test_silence_and_nothing(self):
        a = Analyser()
        a.feed(b"")
        self.assertLess(max(a.bands()), -100)


if __name__ == "__main__":
    unittest.main()
