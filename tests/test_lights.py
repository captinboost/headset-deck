import unittest

import safe  # noqa: F401  (must come first)
from headset_deck import lights


class Lights(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(lights.clean(None), lights.DEFAULTS)
        s = lights.clean({"mode": "x", "color": [1, 2, 999], "brightness": 500, "speed": "a"})
        self.assertEqual(s, {**lights.DEFAULTS, "brightness": 100})

    def test_shade(self):
        self.assertEqual(lights.shade([255, 10, 0], 1), [255, 10, 0])
        self.assertEqual(lights.shade([255, 10, 0], 0), [0, 0, 0])

    def test_messages(self):
        lamp, sent = lights.Lamp(), []
        lamp.fd, lamp.feature = 99, 4
        lamp.zones = [(0, {0: 0, 1: 1, 10: 2, 3: 3}), (1, {0: 0, 1: 1})]
        lamp._write = lambda *a: sent.append(bytes(a))
        lamp._replies = lambda i, c, n, t: [b""] * n
        # Same bytes HeadsetControl uses for its blue breathing light.
        self.assertEqual(lamp.show(lights.BREATHE, [0, 0xB6, 0xFF], 4000), 1)
        self.assertEqual(sent[0][2:], bytes.fromhex("000200b6ff0fa00064"))
        self.assertEqual(lamp.show(lights.OFF), 2)


if __name__ == "__main__":
    unittest.main()
