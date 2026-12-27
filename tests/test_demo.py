import unittest

import numpy as np

import safe  # noqa: F401  (must come first)
from headset_deck import demo
from headset_deck.engine import CHANNELS
from headset_deck.lightshow import Follower


class Demo(unittest.TestCase):
    def test_circle(self):
        x = demo.helicopter()
        self.assertEqual(x.shape, (int(demo.RATE * demo.LAP * demo.LAPS), 8))
        self.assertLessEqual(np.abs(x).max(), 0.9)
        for lap, name in ((0.25, "SR"), (0.75, "SL"), (30 / 360, "FR"), (150 / 360, "RR"), (210 / 360, "RL")):
            mid = int((1 + lap) * demo.LAP * demo.RATE)
            part = np.abs(x[mid - 3000:mid + 3000]).max(axis=0)
            part[CHANNELS.index("LFE")] = 0
            self.assertEqual(CHANNELS[int(part.argmax())], name)
        self.assertTrue(np.allclose((demo.gains(np.arange(360.0)) ** 2).sum(axis=0), 1))
        self.assertEqual(demo.place(demo.LAP / 4), "on your right")


class Follow(unittest.TestCase):
    def test_loud_squashed_music_still_moves(self):
        f = Follower()
        seen = [f.step(0.35 if i % 6 == 0 else 0.22) for i in range(200)][100:]
        self.assertGreater(max(seen), 0.95)
        self.assertLess(min(seen), 0.5)
        for _ in range(12):
            last = f.step(0)
        self.assertLess(last, 0.02)


if __name__ == "__main__":
    unittest.main()
