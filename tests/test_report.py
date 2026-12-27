import getpass
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import safe  # noqa: F401
from headset_deck import report


class Report(unittest.TestCase):
    def setUp(self):
        report.errors.clear()

    def test_scrub(self):
        text = report.scrub(f"{Path.home()}/x alsa_output.usb-Logitech_G733_SERIAL123-00.analog-stereo by {getpass.getuser()}")
        for secret in (str(Path.home()), "SERIAL123", getpass.getuser()):
            self.assertNotIn(secret, text)

    def test_usb_has_no_serial(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "1-1"
            d.mkdir()
            for k, v in {"idVendor": "046d", "idProduct": "0af7", "product": "PRO X 2", "serial": "SECRET9"}.items():
                (d / k).write_text(v + "\n")
            self.assertEqual(report.usb_headsets(Path(t)), ["PRO X 2 (046d:0af7)"])

    def test_link(self):
        q = parse_qs(urlsplit(report.link("No sound & a buzz\nmore", "PipeWire: 1.6")).query)
        self.assertEqual(q["title"], ["No sound & a buzz"])
        self.assertIn("PipeWire: 1.6", q["body"][0])
        for story, info in (("é" * 9000, "x"), ("x", "\n" * 9000), ("", "")):
            self.assertLessEqual(len(report.link(story, info)), report.LIMIT)

    def test_errors(self):
        for i in range(9):
            report.note(f"bad {i}")
        report.note("bad 8")
        self.assertEqual(list(report.errors), [f"bad {i}" for i in range(4, 9)])


if __name__ == "__main__":
    unittest.main()
