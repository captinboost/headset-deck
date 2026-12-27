import re
import struct
import time
import unittest
from pathlib import Path

import safe  # noqa: F401  (must come first)
from headset_deck import device, engine


class Engine(unittest.TestCase):
    def test_links_only_use_real_nodes(self):
        text = engine.build_config(engine.PRESETS["Big bass"], [1] * 16, 0, "x", surround=True)
        for part in text.split("libpipewire-module-filter-chain")[1:]:
            names = re.findall(r"type = \w+ name = (\w+)", part)
            self.assertEqual(len(names), len(set(names)))
            for used in re.findall(r'"(\w+):(?:In|Out)', part):
                self.assertIn(used, names)
        self.assertEqual(text.count("{"), text.count("}"))
        self.assertEqual(text.count("["), text.count("]"))

    def test_presets_fit_headroom(self):
        for tone in engine.PRESETS.values():
            self.assertEqual(engine.clean_tone(tone), tone)

    def test_bad_settings(self):
        self.assertEqual(engine.clean_tone({"bass": 99, "voice": "x", "treble": float("nan")}),
                         {"bass": 9, "voice": 0, "treble": 0})
        engine.write(engine.SETTINGS, "not json")
        self.assertEqual(engine.load_settings()["tone"], engine.PRESETS["Warm"])
        engine.write(engine.SETTINGS, "[]")
        self.assertIsNone(engine.load_settings()["target"])

    def test_settings_round_trip(self):
        s = engine.load_settings()
        s["tone"]["bass"] = 3
        engine.save_settings(s)
        self.assertEqual(engine.load_settings(), s)

    def test_backups(self):
        for f in engine.backups():
            f.unlink()
        s = engine.load_settings()
        s["master"] = 5
        s["saved"]["sound"]["Loud & clear"] = engine.sound_preset(s, True)
        engine.save_settings(s)
        engine.back_up()
        self.assertEqual(len(engine.backups()), 1)
        engine.back_up()
        self.assertEqual(len(engine.backups()), 1)  # nothing changed
        good = engine.backups()[0]
        s["master"] = -3
        engine.save_settings(s)  # too soon for another copy
        self.assertEqual(len(engine.backups()), 1)
        engine.write(engine.SETTINGS, "{broken")
        self.assertEqual(engine.load_settings()["master"], 5)
        engine.restore(good)
        again = engine.load_settings()
        self.assertEqual(again["master"], 5)
        self.assertEqual(again["saved"]["sound"]["Loud & clear"]["surround"], True)
        for i in range(40):
            engine.write(good.with_name(f"settings-20000101-0000{i:02}.json"), "{}")
        engine.write(engine.SETTINGS, '{"master": 1}')
        engine.back_up()
        self.assertEqual(len(engine.backups()), 30)
        for f in engine.backups():
            f.unlink()

    def test_saved_presets_are_cleaned(self):
        self.assertEqual(engine.clean_saved("x"), {"sound": {}, "mic": {}})
        got = engine.clean_saved({"sound": {"a": {"eq": "bad", "master": 99}, "b": 3}, "mic": {"c": {}}})
        self.assertEqual(got["sound"], {"a": {"tone": {"bass": 0, "voice": 0, "treble": 0}, "eq": [0] * 16,
                                              "eq_on": True, "master": 12, "surround": None}})
        self.assertEqual(got["mic"]["c"]["mic_eq_on"], False)

    def test_ear_measurements(self):
        data = engine.HRIR.read_bytes()
        kind, channels, rate = struct.unpack("<HHI", data[20:28])
        self.assertEqual((kind, channels, rate), (3, 2 * len(engine.ANGLES), 48000))
        text = engine.build_config({}, [0] * 16, 0, "x", surround=True)
        self.assertEqual(text.count("hrir.wav"), channels)

    def test_slow_mute_is_waited_for(self):
        real, shown, asked = engine.run, [False], []

        def slow(*cmd):
            """Like PipeWire 1.4: a change shows late, and one that matches what shows is ignored."""
            if cmd[1] == "get-sink-mute":
                if asked and time.monotonic() > asked[0][0]:
                    shown[0] = asked.pop(0)[1]
                return "Mute: yes" if shown[0] else "Mute: no"
            on = cmd[3] == "1"
            if on != shown[0] and not asked:
                asked.append((time.monotonic() + 0.4, on))
            return ""
        engine.run = slow
        try:
            self.assertTrue(engine._set_mute("x", True))
            self.assertTrue(shown[0])
            self.assertTrue(engine._set_mute("x", False))
            self.assertFalse(shown[0] or asked)
            shown[0] = True
            self.assertFalse(engine._set_mute("x", False, patience=0.1))
        finally:
            engine.run = real

    def test_config_target(self):
        engine.write(engine.CONF, "# preset: bass\n")
        self.assertIsNone(engine.config_devices())
        engine.write(engine.CONF, engine.build_config({}, [], 0, 'odd "name"'))
        self.assertEqual(engine.config_devices(), ['odd "name"', None])
        engine.NOISE = Path(__file__)
        s = engine.load_settings()
        s["mic"] = "my mic"
        self.assertIsNone(engine.voice(s))
        s.update(mic_clean=True, mic_eq_on=True)
        text = engine.build_config({}, [], 0, "a", engine.voice(s))
        self.assertIn('target.object = "headset_mic_clean"', text)
        self.assertEqual(text.count('node.name = "headset_mic"'), 1)
        engine.write(engine.CONF, text)
        self.assertEqual(engine.config_devices(), engine.devices("a", engine.voice(s)))
        self.assertIn('target.object = "my mic"', text)
        self.assertEqual(text.count("{"), text.count("}"))

    def test_voice_level(self):
        engine.NOISE = Path(__file__)
        s = {**engine.load_settings(), "mic": "my mic", "mic_even": True}
        text = engine.build_config({}, [], 0, "a", engine.voice(s))
        self.assertIn("webrtc.noise_suppression = false webrtc.high_pass_filter = true webrtc.gain_control = true", text)
        s.update(mic_clean=True, mic_eq_on=True)
        text = engine.build_config({}, [], 0, "a", engine.voice(s))
        self.assertIn(f'node.passive = true target.object = "{engine.MIC}_shaped"', text)
        self.assertEqual(text.count(f'node.name = "{engine.MIC}"'), 1)
        self.assertEqual(text.count("{"), text.count("}"))
        engine.write(engine.CONF, text)
        self.assertEqual(engine.config_devices(), engine.devices("a", engine.voice(s)))
        s["mic_even"] = False  # as earlier versions wrote it, so updating doesn't interrupt the sound
        self.assertEqual(engine.devices("a", engine.voice(s)), ["a", ["my mic", True, True]])
        self.assertEqual(engine.MIC_MAKEUP.keys(), engine.MIC_PRESETS.keys())

    def test_hear_yourself(self):
        out = "alsa_output.usb-Logitech_G933-00.analog-stereo"
        s = {**engine.load_settings(), "target": out, "mic": "alsa_input.usb-Logitech_G933-00.mono-fallback", "sidetone": 50}
        self.assertIsNone(engine.hear(s))  # the headset does its own
        for mic in ("alsa_input.pci-0000_00_1f.3.analog-stereo", "alsa_input.usb-Blue_Yeti-00.analog-stereo", "bluez_input.x"):
            h = engine.hear({**s, "mic": mic})
            self.assertEqual(h, {"mic": mic, "level": 0.25})
        for off in (0, None):
            self.assertIsNone(engine.hear({**s, "mic": mic, "sidetone": off}))
        pci = "pci-0000_00_1f.3.analog-stereo"  # a jack on the PC has no sidetone of its own
        self.assertTrue(engine.hear({**s, "mic": "alsa_input." + pci, "target": "alsa_output." + pci}))
        text = engine.build_config({}, [], 0, out, None, h)
        self.assertEqual(text.count("{"), text.count("}"))
        self.assertIn(f'node.name = "{engine.HEAR}" target.object = "{mic}"', text)
        engine.write(engine.CONF, text)
        self.assertEqual(engine.config_devices(), engine.devices(out, None, h))
        self.assertNotEqual(engine.config_devices(), engine.devices(out, None))
        self.assertNotIn(engine.HEAR, engine.build_config({}, [], 0, out))

    def test_headroom(self):
        flat = [0] * 16
        self.assertAlmostEqual(engine.headroom(engine.PRESETS["Flat"], flat), 0.3548, places=3)
        for tone in engine.PRESETS.values():
            stereo, surround = engine.headroom(tone, flat), engine.headroom(tone, flat, 0, True)
            self.assertGreater(stereo, 0.27)
            self.assertLessEqual(surround, stereo)
            self.assertAlmostEqual(engine.headroom(tone, flat, -6) / stereo, 0.501, places=2)
        self.assertLess(engine.headroom(engine.PRESETS["Big bass"], [12] * 16), 0.09)
        self.assertEqual(engine.clean_master("x"), 0)
        self.assertEqual(engine.clean_master(99), engine.MASTER_HIGH)
        self.assertEqual(engine.clean_eq([1, 2]), flat)
        self.assertEqual(engine.clean_eq([99] + [0] * 15)[0], 12)

    def test_response(self):
        chain = engine.filters({"bass": 9, "voice": 0, "treble": -6}, [0] * 16)
        self.assertAlmostEqual(engine.response(chain, 20), 9, delta=0.6)
        self.assertAlmostEqual(engine.response(chain, 20000), -6, delta=0.6)
        self.assertAlmostEqual(engine.response(chain, 900), 0, delta=0.6)

    def test_start_at_login(self):
        engine.set_start_at_login(True, "/home/a b/50%/deck")
        self.assertIn('Exec="/home/a b/50%%/deck" --hidden\n', engine.AUTOSTART.read_text())
        self.assertTrue(engine.starts_at_login())
        engine.set_start_at_login(False, "")
        engine.set_start_at_login(False, "")
        self.assertFalse(engine.starts_at_login())

    def test_device(self):
        self.assertIsNone(device.parse(None))
        self.assertIsNone(device.parse({"devices": []}))
        d = device.parse({"devices": [{"product": "H", "capabilities": ["CAP_LIGHTS"],
                                       "battery": {"status": "BATTERY_UNAVAILABLE", "level": -1}}]})
        self.assertIsNone(d["battery"])


if __name__ == "__main__":
    unittest.main()
