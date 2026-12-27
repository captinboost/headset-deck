"""Live graph of the processed sound or the mic, with a clipping warning."""
import math
import time

import numpy as np
from PySide6.QtCore import QProcess, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from .engine import BANDS

RATE, SIZE = 48000, 4096
FLOOR, TOP = -60.0, 6.0
GREEN, AMBER, RED = QColor("#2ea043"), QColor("#d29922"), QColor("#e5484d")


def db(x):
    return 20 * math.log10(x) if x > 1e-6 else -120.0


class Analyser:
    """Turns stereo samples into band levels, peaks and a clipping flag."""
    def __init__(self):
        middle = [math.sqrt(a * b) for a, b in zip(BANDS, BANDS[1:])]
        edges = [BANDS[0] ** 2 / middle[0], *middle, 22000]
        freqs = np.fft.rfftfreq(SIZE, 1 / RATE)
        self.groups = [np.flatnonzero((freqs >= a) & (freqs < b)) for a, b in zip(edges, edges[1:])]
        self.groups = [g if len(g) else np.array([int(np.argmin(abs(freqs - f)))])
                       for g, f in zip(self.groups, BANDS)]
        self.window = np.hanning(SIZE)
        self.reset()

    def reset(self, limit=1.0):
        # Processed sound can go past 1.0. A mic can't: it flattens out just below.
        self.limit = limit
        self.recent = np.zeros((SIZE, 2), np.float32)
        self.peak = [0.0, 0.0]
        self.clipped = 0

    def feed(self, data):
        x = np.nan_to_num(np.frombuffer(data, np.float32).reshape(-1, 2))
        if not len(x):
            return
        level = np.abs(x)
        self.peak = [max(a, float(b)) for a, b in zip(self.peak, level.max(axis=0))]
        self.clipped += int((level > self.limit).any(axis=1).sum())
        self.recent = np.concatenate((self.recent, x))[-SIZE:]

    def take(self):
        """Peaks and clipped samples since the last call."""
        out = self.peak, self.clipped
        self.peak, self.clipped = [0.0, 0.0], 0
        return out

    def bands(self):
        power = (np.abs(np.fft.rfft(self.recent * self.window[:, None], axis=0)) ** 2).max(axis=1)
        # Scaled so a full-volume tone reads 0 dB.
        scale = (self.window.sum() / 2) ** 2 * 1.5
        return [10 * math.log10(max(float(power[g].sum()) / scale, 1e-12)) for g in self.groups]


class Meter(QWidget):
    """Runs only while it is on screen."""
    over = Signal(float)  # dB past the limit

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(132)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Sound level graph")
        self.source, self.mic = None, False
        self.analyser = Analyser()
        self.rest = b""
        self.bars, self.levels = [FLOOR] * len(BANDS), [FLOOR, FLOOR]
        self.highest, self.highest_at, self.clip_at = -120.0, 0.0, -99.0
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._retry)
        self.process.errorOccurred.connect(self._retry)
        self.retry = QTimer(self, singleShot=True, interval=2000)
        self.retry.timeout.connect(self.start)
        self.frame = QTimer(self, interval=40)
        self.frame.timeout.connect(self.tick)

    def watch(self, source, mic=False):
        if source != self.source:
            self.stop()
            self.source, self.mic = source, mic
            self.highest, self.clip_at = -120.0, -99.0
            self.update()
            self.start()

    def start(self):
        if not self.source or not self.isVisible() or self.process.state() != QProcess.ProcessState.NotRunning:
            return
        self.rest = b""
        self.analyser.reset(0.999 if self.mic else 1.0)
        self.process.start("parec", ["-d", self.source, "--format=float32le", f"--rate={RATE}",
                                     "--channels=2", "--latency-msec=30", "--client-name=Headset Deck",
                                     "--stream-name=Level graph"])
        self.frame.start()

    def stop(self):
        self.retry.stop()
        self.frame.stop()
        self.process.blockSignals(True)
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        self.process.blockSignals(False)

    def _retry(self, *_):
        if self.isVisible():
            self.retry.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.stop()

    def _read(self):
        data = self.rest + bytes(self.process.readAllStandardOutput())
        whole = len(data) // 8 * 8
        self.rest = data[whole:]
        self.analyser.feed(data[:whole])

    def tick(self):
        now = time.monotonic()
        peaks, clipped = self.analyser.take()
        peaks = [db(p) for p in peaks]
        self.levels = [max(p, old - 2.0, FLOOR) for p, old in zip(peaks, self.levels)]
        self.bars = [max(b, old - 2.5, FLOOR) for b, old in zip(self.analyser.bands(), self.bars)]
        if max(peaks) >= self.highest or now - self.highest_at > 3:
            self.highest, self.highest_at = max(peaks), now
        if clipped:
            self.clip_at = now
            if not self.mic:
                self.over.emit(max(peaks))
        self.update()

    def clipping(self):
        return time.monotonic() - self.clip_at < 3

    def status(self):
        if self.clipping():
            return "CLIPPING – turn the mic down" if self.mic else "CLIPPING – turn down Master", RED
        if self.highest < FLOOR:
            return "Can't hear anything" if self.mic else "No sound playing", None
        if self.highest > -1:
            return f"Peak {self.highest:.1f} dB – right on the edge", AMBER
        return f"Peak {self.highest:.1f} dB – no clipping", GREEN

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal, small = self.palette(), self.font()
        small.setPointSizeF(max(6.5, small.pointSizeF() * 0.8))
        text = pal.windowText().color()
        faint = QColor(text)
        faint.setAlpha(45)
        line = p.fontMetrics().height()
        status, colour = self.status()
        p.setPen(text)
        p.drawText(QRectF(0, 0, self.width(), line), Qt.AlignmentFlag.AlignLeft, "Your mic" if self.mic else "Sound after EQ")
        font = p.font()
        font.setBold(self.clipping())
        p.setFont(font)
        p.setPen(colour or text)
        p.drawText(QRectF(0, 0, self.width(), line), Qt.AlignmentFlag.AlignRight, status)

        p.setFont(small)
        foot = p.fontMetrics().height()
        left = p.fontMetrics().horizontalAdvance("-60") + 6
        top, bottom = line + 5, self.height() - foot - 2
        def y(level):
            return bottom - (max(FLOOR, min(TOP, level)) - FLOOR) / (TOP - FLOOR) * (bottom - top)
        meters = 46
        right = self.width() - meters - 12
        danger = QColor(RED)
        danger.setAlpha(150 if self.clipping() else 40)
        for a, b in ((left, right), (right + 12, self.width())):
            p.fillRect(QRectF(a, top, b - a, bottom - top), pal.base())
            p.fillRect(QRectF(a, top, b - a, y(0) - top), danger)
        for level in (0, -20, -40, -60):
            p.setPen(QPen(RED if level == 0 else faint, 1))
            p.drawLine(int(left), int(y(level)), int(right), int(y(level)))
            p.drawLine(int(right + 12), int(y(level)), self.width(), int(y(level)))
            p.setPen(text)
            p.drawText(QRectF(0, y(level) - foot / 2, left - 5, foot), Qt.AlignmentFlag.AlignRight, str(level))

        shine = QLinearGradient(0, top, 0, bottom)
        shine.setColorAt(0, pal.highlight().color().lighter(135))
        shine.setColorAt(1, pal.highlight().color().darker(170))

        def bar(x, w, level):
            if level > FLOOR:
                p.fillRect(QRectF(x, y(level), w, bottom - y(level)), shine)
        step = (right - left) / len(BANDS)
        for i, (freq, level) in enumerate(zip(BANDS, self.bars)):
            bar(left + i * step + 2, step - 4, level)
            p.setPen(text)
            p.drawText(QRectF(left + i * step, bottom + 1, step, foot), Qt.AlignmentFlag.AlignCenter,
                       f"{freq / 1000:g}k" if freq >= 1000 else str(freq))
        for i, level in enumerate(self.levels):
            x = right + 12 + i * meters / 2
            shade = RED if level > 0 else AMBER if level > -1 else GREEN
            if level > FLOOR:
                p.fillRect(QRectF(x + 3, y(level), meters / 2 - 6, bottom - y(level)), shade)
            p.setPen(text)
            p.drawText(QRectF(x, bottom + 1, meters / 2, foot), Qt.AlignmentFlag.AlignCenter, "LR"[i])
        p.end()
