"""Runs the chosen light mode, including the two the headset can't do alone."""
import array

from PySide6.QtCore import QObject, QProcess, QTimer

from . import lights


class Follower:
    """Turns sound into 0-1 brightness: quick to rise, slower to fall, and
    stretched between the quietest and loudest of the last few seconds, so
    both soft and squashed-loud music move the lights."""
    def __init__(self):
        self.loud, self.quiet, self.value = 0.02, 0.0, 0.0

    def step(self, level):
        self.loud = max(level, self.loud * 0.985, 0.01)
        self.quiet = min(level, self.quiet + (self.loud - self.quiet) * 0.02)
        floor = 0.85 * self.quiet
        target = (level - floor) / (self.loud - floor) if level > 0.002 else 0.0
        self.value = target if target > self.value else self.value * 0.5 + target * 0.5
        return self.value


class LightShow(QObject):
    def __init__(self, submit):
        """submit(work, then): run work in the headset's queue."""
        super().__init__()
        self.submit, self.lamp = submit, lights.Lamp()
        self.settings, self.source = lights.clean(None), None
        self.busy, self.lit, self.last = False, False, None
        self.follower, self.level, self.rest = Follower(), 0.0, b""
        self.frame = QTimer(self)
        self.frame.timeout.connect(self._step)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._ended)
        self.process.errorOccurred.connect(self._ended)
        self.retry = QTimer(self, singleShot=True, interval=2000)
        self.retry.timeout.connect(self._listen)

    def needs_app(self):
        return self.settings["mode"] in ("flash", "sound")

    def follow(self, source):
        """Which output the sound mode listens to."""
        if source != self.source:
            self.source = source
            if self.settings["mode"] == "sound":
                self._stop_listening()
                self._listen()

    def apply(self, settings):
        self.settings = s = lights.clean(settings)
        mode, speed = s["mode"], s["speed"] / 100
        self.last = None
        if mode != "sound":
            self._stop_listening()
        if not self.needs_app():
            self.frame.stop()
        if mode == "flash":
            # At most 2.5 flashes a second: faster can set off seizures.
            self.frame.start(round(1000 - 800 * speed))
        elif mode == "sound":
            self._listen()
            self.frame.start(70)
        elif mode:
            self._send(*self._built_in())

    def _built_in(self):
        s = self.settings
        color, speed = lights.shade(s["color"], s["brightness"] / 100), s["speed"] / 100
        return {"off": (lights.OFF,), "solid": (lights.SOLID, color),
                "breathe": (lights.BREATHE, color, 10000 - 8500 * speed),
                "cycle": (lights.CYCLE, color, 20000 - 17000 * speed)}[s["mode"]]

    def again(self, returned):
        """The headset loses its colours when switched off, so send them again."""
        mode = self.settings["mode"]
        if mode in ("off", "solid") or (returned and mode and not self.needs_app()):
            self._send(*self._built_in())
        self.last = None

    def _send(self, *what):
        self.submit(lambda: self.lamp.show(*what), None)

    def _step(self):
        if self.busy:  # still waiting for the headset: skip a frame, don't queue up
            return
        s = self.settings
        if s["mode"] == "flash":
            self.lit = not self.lit
            amount = float(self.lit)
        else:
            amount, self.level = 0.12 + 0.88 * self.follower.step(self.level), 0.0
        color = lights.shade(s["color"], amount * s["brightness"] / 100)
        if color == self.last:
            return
        self.last, self.busy = color, True
        self.submit(lambda: self.lamp.show(lights.SOLID, color), self._sent)

    def _sent(self, _):
        self.busy = False

    # ---- listening, for the sound mode

    def _listen(self):
        if not self.source or self.process.state() != QProcess.ProcessState.NotRunning:
            return
        self.rest = b""
        self.process.start("parec", ["-d", self.source, "--format=s16le", "--rate=6000", "--channels=1",
                                     "--latency-msec=30", "--client-name=Headset Deck", "--stream-name=Lights"])

    def _read(self):
        data = self.rest + bytes(self.process.readAllStandardOutput())
        whole = len(data) // 2 * 2
        self.rest = data[whole:]
        x = array.array("h", data[:whole])
        if x:
            self.level = max(self.level, (sum(v * v for v in x) / len(x)) ** 0.5 / 32768)

    def _ended(self, *_):
        if self.settings["mode"] == "sound":
            self.retry.start()

    def _stop_listening(self):
        self.retry.stop()
        self.process.blockSignals(True)
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        self.process.blockSignals(False)
        self.level = 0.0

    def stop(self):
        """Closing the app: leave the plain colour on if the app was driving the lights."""
        self.frame.stop()
        self._stop_listening()
        if self.needs_app():
            s = self.settings
            self._send(lights.SOLID, lights.shade(s["color"], s["brightness"] / 100))
