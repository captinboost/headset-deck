"""Import this before anything from headset_deck: it keeps the tests away from
the real settings, sound config and start-up entry of whoever runs them."""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

if any(name.startswith("headset_deck") for name in sys.modules):
    raise RuntimeError("import safe before headset_deck")
folder = tempfile.mkdtemp(prefix="headset-deck-test-")
atexit.register(shutil.rmtree, folder, True)
for name, file in (("CONF", "chain.conf"), ("SETTINGS", "s/settings.json"), ("AUTOSTART", "a/x.desktop")):
    os.environ["HEADSET_DECK_" + name] = f"{folder}/{file}"
os.environ["HEADSET_DECK_SERVICE"] = "headset-deck-test.service"
os.environ["HEADSET_DECK_PREFIX"] = "headset"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from headset_deck import engine  # noqa: E402

for path in (engine.CONF, engine.SETTINGS, engine.AUTOSTART):
    if not str(path).startswith(folder):
        raise RuntimeError(f"tests would touch {path}")
