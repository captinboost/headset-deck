"""The window and tray icon."""
import argparse
import json
import math
import os
import signal
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox,
                               QDialog, QFrame, QInputDialog, QMessageBox, QPlainTextEdit, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QMainWindow, QMenu, QPushButton, QScrollArea, QSlider,
                               QSystemTrayIcon, QTabWidget, QVBoxLayout, QWidget)

from . import __version__, demo, device, engine, lights, report, theme
from .lightshow import LightShow
from .meter import Meter

NAME = "Headset Deck"
MAKER = "BoostNet Creations"
TAGLINE = "The Logitech headset app for Linux, because Logitech won't make you one."
CREDITS = (f"Made by {MAKER}, with a lot of help from Claude  ·  "
           f"Unofficial, not made or supported by Logitech  ·  v{__version__}")
COLORS = {"Red": "#ff0000", "Orange": "#ff5a00", "Yellow": "#ffc800", "Green": "#00ff00", "Aqua": "#00ffc8",
          "Blue": "#0046ff", "Purple": "#8c00ff", "Pink": "#ff0078", "White": "#ffffff"}
LIGHT_MODES = [("solid", "Solid"), ("breathe", "Breathe"), ("flash", "Flash"), ("sound", "Go to sound"),
               ("cycle", "Colour cycle"), ("off", "Off")]
MIC_HINT = "Records you for 4 seconds, plays it back, then deletes it."


class Jobs(QObject):
    """Runs slow commands off the window's thread, one at a time per lane."""
    done = Signal(object, object, object)

    def __init__(self, on_error):
        super().__init__()
        self.lanes = {n: ThreadPoolExecutor(1) for n in ("sound", "device", "test", "mic")}
        self.on_error = on_error
        self.done.connect(self._finish)

    def run(self, lane, work, then=None):
        def job():
            try:
                result, error = work(), None
            except Exception as e:  # shown to the user in _finish
                result, error = None, e
            self.done.emit(then, result, error)
        try:
            self.lanes[lane].submit(job)
        except RuntimeError:  # already quitting
            pass

    def _finish(self, then, result, error):
        if error:
            self.on_error(error)
        if then:
            then(result)

    def stop(self):
        for lane in self.lanes.values():
            lane.shutdown(wait=True)


class Later(QTimer):
    """Calls back once, shortly after the last trigger, so dragging a slider stays light."""
    def __init__(self, ms, call):
        super().__init__(singleShot=True, interval=ms)
        self.timeout.connect(call)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = engine.load_settings()
        self.jobs = Jobs(self.show_error)
        self.mode_now = None
        self.plugged = set()
        self.testing = False
        self.mic_busy = False
        self.quitting = False
        self.settings["lights"] = lights.clean(self.settings["lights"])
        self.show_lights = LightShow(lambda work, then: self.jobs.run("device", work, then))
        self.seen, self.answering = False, False
        self.turned_down = 0.0
        self.setWindowTitle(NAME)
        self.setWindowIcon(theme.icon())
        self.device, self.colors = None, False
        self._build()
        self._build_tray()
        self.error_over = Later(12000, lambda: (self.message.clear(), self.message.hide()))
        self.tone_later = Later(80, self.apply_tone)
        self.volume_later = Later(60, self.apply_volume)
        self.sidetone_later = Later(250, self.apply_sidetone)
        self.mic_later = Later(60, self.apply_mic_volume)
        self.tabs.currentChanged.connect(self.show_meter)
        self.tabs.currentChanged.connect(self.show_saved)
        self.poll = QTimer(self, interval=4000)
        self.poll.timeout.connect(self.refresh)
        self.battery_poll = QTimer(self, interval=60000)
        self.battery_poll.timeout.connect(self.refresh_device)
        self.show_tone()
        self.fill_tray()
        self.show_saved()
        self.jobs.run("sound", self._first_start, self.show_sound)
        self.refresh_device()
        self.poll.start()
        self.battery_poll.start()

    # ---- layout

    def _build(self):
        page = QVBoxLayout()
        page.setSpacing(10)

        page.setContentsMargins(18, 14, 18, 10)
        right = Qt.AlignmentFlag.AlignRight
        logo = QLabel()
        ratio = self.devicePixelRatioF()
        picture = QPixmap.fromImage(theme.draw_logo(round(72 * ratio)))
        picture.setDevicePixelRatio(ratio)
        logo.setPixmap(picture)
        self.title = self._named(QLabel("Looking for your headset…", alignment=right), "device")
        self.battery = self._named(QLabel(alignment=right), "battery")
        head, names, status = QHBoxLayout(), QVBoxLayout(), QVBoxLayout()
        names.setSpacing(1)
        for text, name in ((MAKER.upper(), "maker"), (NAME, "brand"), (TAGLINE, "tagline")):
            names.addWidget(self._named(QLabel(text), name))
        status.addStretch(1)
        status.addWidget(self.title)
        status.addWidget(self.battery)
        status.addStretch(1)
        head.setSpacing(14)
        head.addWidget(logo)
        head.addLayout(names)
        head.addStretch(1)
        head.addLayout(status)
        page.addLayout(head)
        cards = QHBoxLayout()
        cards.setSpacing(12)
        page.addLayout(cards)

        out = QGroupBox("Output")
        grid = QGridLayout(out)
        self.output = QComboBox()
        self.output.activated.connect(self.change_output)
        self.volume, self.volume_text = self._slider(0, 100, lambda v: f"{v}%")
        self.volume.valueChanged.connect(lambda: self.volume_later.start())
        self._row(grid, 0, "Headset", self.output)
        self._row(grid, 1, "Volume", self.volume, self.volume_text)
        self.extras = QWidget()
        grid.addWidget(self.extras, 2, 0, 1, 3)
        grid.setRowStretch(3, 1)
        grid.setVerticalSpacing(10)
        cards.addWidget(out, 1)

        mode = QGroupBox("Mode")
        v = QVBoxLayout(mode)
        row = QHBoxLayout()
        self.modes = QButtonGroup(self)
        self.mode_buttons = {}
        for i, (sink, text) in enumerate(((engine.STEREO, "Stereo"),
                                          (engine.SURROUND, "7.1 surround"))):
            b = QPushButton(text, checkable=True)
            self.modes.addButton(b, i)
            self.mode_buttons[sink] = b
            b.clicked.connect(lambda _=False, s=sink: self.set_mode(s))
            row.addWidget(b)
        v.addLayout(row)
        row = QHBoxLayout()
        self.mode_hint = self._named(QLabel(wordWrap=True), "hint")
        self.mode_hint.setMinimumHeight(self.fontMetrics().lineSpacing() * 3 + 2)
        v.addWidget(self.mode_hint)
        self.test = QPushButton("Test 7.1")
        self.test.clicked.connect(self.toggle_test)
        row.addWidget(self.test)
        self.heli = QPushButton("Helicopter")
        self.heli.setToolTip("A helicopter flies around your head, clockwise, twice")
        self.heli.clicked.connect(self.toggle_heli)
        self.heli_stop, self.heli_from = threading.Event(), None
        self.heli_clock = QTimer(self, interval=200)
        self.heli_clock.timeout.connect(self.show_heli)
        row.addWidget(self.heli)
        v.addLayout(row)
        cards.addWidget(mode, 1)

        tone = QWidget()
        v = QVBoxLayout(tone)
        row = QHBoxLayout()
        self.presets = {}
        for name in engine.PRESETS:
            b = QPushButton(name, checkable=True)
            b.clicked.connect(lambda _=False, n=name: self.pick_preset(n))
            self.presets[name] = b
            row.addWidget(b)
        v.addLayout(row)
        grid = QGridLayout()
        self.tones = {}
        for i, (key, text) in enumerate((("bass", "Bass"), ("voice", "Voices"), ("treble", "Treble"))):
            s, label = self._slider(engine.LOWEST, engine.HIGHEST, lambda x: f"{x:+d} dB" if x else "0 dB")
            s.valueChanged.connect(self.tone_moved)
            self.tones[key] = s
            self._row(grid, i, text, s, label)
        v.addLayout(grid)
        v.addStretch(1)
        self.tabs = QTabWidget()
        self.tabs.addTab(tone, "Tone")
        self.tabs.addTab(self._build_eq(), f"{len(engine.BANDS)}-band EQ")
        self.tabs.addTab(self._build_mic(), "Mic")
        self.tabs.addTab(self._build_mic_eq(), "Mic EQ")
        self.light_tab = self.tabs.addTab(self._build_lights(), "Lights")
        self.meter = Meter()
        self.meter.over.connect(self.too_loud)
        card = self._named(QFrame(), "card")
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 10, 14, 8)
        v.addWidget(self.meter)
        page.addWidget(card)
        row = QHBoxLayout()
        self.saved_name = QLabel()
        self.saved_name.setMinimumWidth(120)
        self.saved_box = QComboBox()
        self.saved_box.activated.connect(lambda i: self.use_saved(self.saved_kind(), self.saved_box.itemText(i)))
        self.save_button = QPushButton("Save as…")
        self.save_button.clicked.connect(self.save_preset)
        self.delete_button = QPushButton("Delete")
        self.delete_button.clicked.connect(self.delete_preset)
        row.addWidget(self.saved_name)
        row.addWidget(self.saved_box, 1)
        row.addWidget(self.save_button)
        row.addWidget(self.delete_button)
        page.addLayout(row)
        page.addWidget(self.tabs)

        grid = QGridLayout(self.extras)
        grid.setContentsMargins(0, 0, 0, 0)
        self.sidetone, self.sidetone_text = self._slider(0, 100, lambda x: f"{x}%" if x else "Off")
        if self.settings["sidetone"] is None:
            self.sidetone_text.setText("Not set")
        else:
            self._quiet(self.sidetone, self.settings["sidetone"], self.sidetone_text)
        self.sidetone.valueChanged.connect(lambda: self.sidetone_later.start())
        self.sidetone_name = self._row(grid, 0, "Hear yourself", self.sidetone, self.sidetone_text)
        self.sidetone_hint = QLabel("Your PC does this for a separate mic. Use it with headphones: speakers would squeal.",
                                    wordWrap=True)
        grid.addWidget(self.sidetone_hint, 2, 0, 1, 3)
        lights = QHBoxLayout()
        self.lights = []
        for text, on in (("On", True), ("Off", False)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, x=on: self.jobs.run("device", lambda: device.set_lights(x)))
            self.lights.append(b)
            lights.addWidget(b)
        lights.addStretch(1)
        self.lights_name = self._row(grid, 1, "Lights", lights)
        self.extras.hide()

        self.tray_box = QCheckBox("Keep running in the tray when closed", checked=bool(self.settings["tray"]))
        self.tray_box.toggled.connect(lambda on: self.remember(tray=on))
        self.login_box = QCheckBox("Start in the tray when I log in", checked=engine.starts_at_login())
        self.login_box.toggled.connect(self.change_login)
        self.undo = QPushButton("Restore a backup…")
        self.undo.clicked.connect(self.restore_backup)
        self.message = self._named(QLabel(wordWrap=True), "error")
        self.report_button = QPushButton("Report a problem…")
        self.report_button.clicked.connect(self.report_problem)
        ticks = QVBoxLayout()  # one above the other, so it still fits a narrow window
        ticks.setSpacing(4)
        ticks.addWidget(self.login_box)
        ticks.addWidget(self.tray_box)
        row = QHBoxLayout()
        row.addLayout(ticks)
        row.addStretch(1)
        row.addWidget(self.undo)
        row.addWidget(self.report_button)
        page.addLayout(row)
        self.message.hide()
        page.addWidget(self.message)
        page.addStretch(1)
        page.addWidget(self._named(QFrame(), "line"))
        page.addWidget(self._named(QLabel(CREDITS, alignment=Qt.AlignmentFlag.AlignCenter), "footer"))

        body = QWidget()
        body.setLayout(page)
        # Scrolls when the window is small, as it often is on a tiling desktop.
        self.scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        self.scroll.setWidget(body)
        self.setCentralWidget(self.scroll)
        self.setMinimumSize(360, 240)
        for w in (*body.findChildren(QSlider), *body.findChildren(QComboBox)):
            w.installEventFilter(self)
        room = self.screen().availableGeometry()
        self.resize(min(900, room.width()), min(950, room.height() - 40))

    def eventFilter(self, thing, event):
        """While the page scrolls, the wheel moves the page, not the slider under the mouse."""
        if event.type() == QEvent.Type.Wheel:
            bar = self.scroll.verticalScrollBar()
            if bar.maximum() > 0:
                bar.setValue(bar.value() - (event.pixelDelta().y() or event.angleDelta().y() // 2))
                return True
        return super().eventFilter(thing, event)

    @staticmethod
    def _named(widget, name):
        """Tags a widget so the stylesheet in theme.py can find it."""
        widget.setObjectName(name)
        return widget

    def _build_mic(self):
        tab = QWidget()
        v = QVBoxLayout(tab)
        grid = QGridLayout()
        self.mic = QComboBox()
        self.mic.activated.connect(self.change_mic)
        self.mic_volume, self.mic_text = self._slider(0, 150, lambda x: f"{x}%")
        self.mic_volume.valueChanged.connect(lambda: self.mic_later.start())
        self._row(grid, 0, "Microphone", self.mic)
        self._row(grid, 1, "Mic volume", self.mic_volume, self.mic_text)
        v.addLayout(grid)
        self.mute = QCheckBox("Mute my mic")
        self.mute.clicked.connect(self.set_mute)
        self.clean = QCheckBox("Reduce background noise (keeps the mic open, so uses a bit more battery)",
                               checked=bool(self.settings["mic_clean"]))
        self.clean.clicked.connect(self.set_clean)
        self.clean.setVisible(engine.NOISE.exists())
        self.even = QCheckBox("Automatic voice level: turns you up if you're quiet (also keeps the mic open)",
                              checked=bool(self.settings["mic_even"]))
        self.even.clicked.connect(self.set_even)
        self.even.setVisible(engine.NOISE.exists())
        v.addWidget(self.mute)
        v.addWidget(self.clean)
        v.addWidget(self.even)
        row = QHBoxLayout()
        self.mic_test = QPushButton("Test my mic")
        self.mic_test.clicked.connect(self.test_mic)
        self.mic_hint = QLabel(MIC_HINT, wordWrap=True)
        row.addWidget(self.mic_test)
        row.addWidget(self.mic_hint, 1)
        v.addLayout(row)
        v.addWidget(QLabel("The graph above shows your mic while this tab is open. Over 100% can add hiss.",
                           wordWrap=True))
        v.addStretch(1)
        return tab

    def _bands(self, values, moved):
        """A row of upright sliders, one per band."""
        grid = QGridLayout()
        grid.setHorizontalSpacing(2)
        sliders = []
        for i, freq in enumerate(engine.BANDS):
            name = f"{freq / 1000:g}k" if freq >= 1000 else str(freq)
            s = QSlider(Qt.Orientation.Vertical, minimum=-engine.BAND_RANGE, maximum=engine.BAND_RANGE)
            s.setMinimumHeight(112)
            s.setPageStep(2)
            s.setAccessibleName(f"{name} hertz")
            s.describe, s.value_label = (lambda x: f"{x:+d}" if x else "0"), QLabel()
            self._quiet(s, round(values[i]), s.value_label)
            s.valueChanged.connect(moved)
            for row, w in enumerate((s.value_label, s, QLabel(name))):
                grid.addWidget(w, row, i, Qt.AlignmentFlag.AlignHCenter)
            grid.setColumnStretch(i, 1)
            grid.setColumnMinimumWidth(i, 30)
            sliders.append(s)
        grid.setRowMinimumHeight(1, 118)
        grid.setVerticalSpacing(8)
        return grid, sliders

    def _build_lights(self):
        tab = QWidget()
        outer = QVBoxLayout(tab)
        self.no_lights = self._named(QLabel("Looking for your headset…", wordWrap=True), "hint")
        self.light_controls = QWidget()
        outer.addWidget(self.no_lights)
        outer.addWidget(self.light_controls)
        outer.addStretch(1)
        self.light_controls.hide()
        v = QVBoxLayout(self.light_controls)
        v.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.light_modes, self.swatches = {}, {}
        for mode, text in LIGHT_MODES:
            b = QPushButton(text, checkable=True)
            b.clicked.connect(lambda _=False, m=mode: self.change_lights(mode=m))
            self.light_modes[mode] = b
            row.addWidget(b)
        v.addLayout(row)
        row = QHBoxLayout()
        for name, code in COLORS.items():
            b = QPushButton()
            b.setFixedSize(38, 32)
            self.swatches[code] = b
            b.setToolTip(name)
            b.setAccessibleName(name)
            b.clicked.connect(lambda _=False, c=code: self.pick_color(QColor(c)))
            row.addWidget(b)
        row.addStretch(1)
        self.color = QPushButton("Choose colour…")
        self.color.clicked.connect(self.choose_color)
        row.addWidget(self.color)
        v.addLayout(row)
        self.chosen = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.chosen.setMinimumHeight(34)
        v.addWidget(self.chosen)
        grid = QGridLayout()
        self.light_later = Later(120, self.apply_lights)
        self.light_level, a = self._slider(0, 100, lambda x: f"{x}%")
        self.light_speed, b = self._slider(0, 100, lambda x: f"{x}%")
        self._quiet(self.light_level, self.settings["lights"]["brightness"], a)
        self._quiet(self.light_speed, self.settings["lights"]["speed"], b)
        for s in (self.light_level, self.light_speed):
            s.valueChanged.connect(self.light_later.start)
        self._row(grid, 0, "Brightness", self.light_level, a)
        self._row(grid, 1, "Speed", self.light_speed, b)
        v.addLayout(grid)
        self.light_hint = QLabel(wordWrap=True)
        v.addWidget(self.light_hint)
        v.addStretch(1)
        self.show_light_choice()
        return tab

    def _build_mic_eq(self):
        tab = QWidget()
        v = QVBoxLayout(tab)
        top = QHBoxLayout()
        self.mic_eq_on = QCheckBox("Use the mic equaliser", checked=bool(self.settings["mic_eq_on"]))
        self.mic_eq_on.clicked.connect(self.toggle_mic_eq)
        top.addWidget(self.mic_eq_on)
        top.addStretch(1)
        for name in engine.MIC_PRESETS:
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, n=name: self.pick_mic_preset(n))
            top.addWidget(b)
        v.addLayout(top)
        master = QGridLayout()
        self.mic_master, self.mic_master_text = self._slider(engine.MASTER_LOW, engine.MASTER_HIGH,
                                                             lambda x: f"{x:+d} dB" if x else "0 dB")
        self._quiet(self.mic_master, round(self.settings["mic_master"]), self.mic_master_text)
        self.mic_master.valueChanged.connect(self.mic_eq_moved)
        self._row(master, 0, "Mic master", self.mic_master, self.mic_master_text)
        v.addLayout(master)
        grid, self.mic_bands = self._bands(self.settings["mic_eq"], self.mic_eq_moved)
        v.addLayout(grid, 1)
        v.addWidget(QLabel("Use Test my mic on the Mic tab to hear how you sound to others.", wordWrap=True))
        return tab

    def _build_eq(self):
        tab = QWidget()
        v = QVBoxLayout(tab)
        top = QHBoxLayout()
        self.eq_on = QCheckBox("Use the equaliser", checked=bool(self.settings["eq_on"]))
        self.eq_on.toggled.connect(self.eq_moved)
        reset = QPushButton("Reset")
        reset.clicked.connect(self.reset_eq)
        top.addWidget(self.eq_on)
        top.addStretch(1)
        top.addWidget(reset)
        v.addLayout(top)
        master = QGridLayout()
        self.master, self.master_text = self._slider(engine.MASTER_LOW, engine.MASTER_HIGH,
                                                     lambda x: f"{x:+d} dB" if x else "0 dB")
        self._quiet(self.master, round(self.settings["master"]), self.master_text)
        self.master.valueChanged.connect(self.master_moved)
        self._row(master, 0, "Master", self.master, self.master_text)
        self.auto = QCheckBox("Turn Master down for me if it clips (while this window is open)",
                              checked=bool(self.settings["auto"]))
        self.auto.toggled.connect(lambda on: self.remember(auto=on))
        master.addWidget(self.auto, 1, 1)
        v.addLayout(master)
        grid, self.bands = self._bands(self.settings["eq"], self.eq_moved)
        v.addLayout(grid, 1)
        note = QLabel("Deep bass on the left, top treble on the right. Master covers the Tone tab too.", wordWrap=True)
        v.addWidget(note)
        return tab

    def _slider(self, low, high, text):
        s = QSlider(Qt.Orientation.Horizontal, minimum=low, maximum=high)
        s.setPageStep(max(1, (high - low) // 10))
        label = QLabel(text(s.value()))
        label.setMinimumWidth(58)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        s.valueChanged.connect(lambda v: label.setText(text(v)))
        s.describe, s.value_label = text, label
        return s, label

    @staticmethod
    def _row(grid, r, name, item, value=None):
        label = QLabel(name)
        label.setMinimumWidth(95)
        grid.addWidget(label, r, 0)
        if isinstance(item, QHBoxLayout):
            grid.addLayout(item, r, 1)
        else:
            item.setAccessibleName(name)
            grid.addWidget(item, r, 1)
        if value:
            grid.addWidget(value, r, 2)
        grid.setColumnStretch(1, 1)
        return label

    def _build_tray(self):
        self.tray = None
        self.tray_box.setVisible(QSystemTrayIcon.isSystemTrayAvailable())
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        menu = QMenu(self)
        menu.addAction("Show " + NAME, self.bring_up)
        menu.addSeparator()
        self.tray_modes = {}
        for sink, text in ((engine.STEREO, "Stereo"), (engine.SURROUND, "7.1 surround")):
            a = QAction(text, menu, checkable=True)
            a.triggered.connect(lambda _=False, s=sink: self.set_mode(s))
            menu.addAction(a)
            self.tray_modes[sink] = a
        menu.addSeparator()
        self.tray_mute = QAction("Mute mic", menu, checkable=True)
        self.tray_mute.triggered.connect(self.set_mute)
        menu.addAction(self.tray_mute)
        menu.addSeparator()
        self.tray_saved = {"sound": menu.addMenu("My sound presets"), "mic": menu.addMenu("My mic presets")}
        for name in engine.PRESETS:
            menu.addAction(name, lambda n=name: self.pick_preset(n))
        menu.addSeparator()
        menu.addAction("Quit", self.quit)
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip(NAME)
        self.tray.activated.connect(
            lambda why: self.bring_up() if why == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()

    @staticmethod
    def _quiet(slider, value, label=None):
        slider.blockSignals(True)
        slider.setValue(value)
        slider.blockSignals(False)
        if label:
            label.setText(slider.describe(slider.value()))

    # ---- sound

    def _first_start(self):
        """Runs off-thread: pick the headset and load the filter chain if it isn't ours yet."""
        target = self.settings["target"]
        fresh = not target
        if fresh:  # don't guess: wait for a headset, or for the user to choose an output
            target = next((s["name"] for s in engine.sinks() if s["headset"]), None)
        mic = self.settings["mic"]
        new_mic = not mic
        if new_mic:
            mic = next((m["name"] for m in engine.mics() if m["headset"]), None)
        now = {**self.settings, "mic": mic, "target": target}
        v, h = engine.voice(now), engine.hear(now)
        if target and (engine.config_devices() != engine.devices(target, v, h) or not engine.node_ids()):
            engine.start(*self.sound(), target, v, h)
        if target and fresh:
            engine.set_default(engine.STEREO)
            if mic and new_mic:
                engine.set_default_mic(mic)
        return self._read(target, mic)

    @staticmethod
    def _read(target, mic):
        return {"mic": mic, "mics": engine.mics(), "default_mic": engine.get_default_mic(),
                "target": target, "sinks": engine.sinks(), "default": engine.get_default()}

    def refresh(self):
        if self.isVisible() or self.tray:
            target = self.settings["target"]
            mic = self.settings["mic"]
            work = (lambda: self._read(target, mic)) if target and mic else self._first_start
            self.jobs.run("sound", work, self.show_sound)

    def show_sound(self, state):
        if not state:
            return
        if state["target"] and not self.settings["target"]:
            self.remember(target=state["target"])
        if state["mic"] and not self.settings["mic"]:
            self.remember(mic=state["mic"])
        target = self.settings["target"]
        rows = [(s["title"], s["name"]) for s in state["sinks"]]
        self._fill(self.output, rows, target, "Unplugged headset")
        for s in state["sinks"]:
            if s["name"] == target and not self.volume.isSliderDown() and not self.volume_later.isActive():
                self._quiet(self.volume, s["volume"], self.volume_text)
        self.plugged = {d["name"] for d in state["sinks"] + state["mics"]}
        self.show_mics(state)
        self.show_extras()
        self.show_meter()
        self.show_lights.follow(target + ".monitor" if target in self.plugged else None)
        self.show_mode(state["default"])

    @staticmethod
    def _fill(box, rows, chosen, missing):
        if box.view().isVisible():
            return
        if chosen and chosen not in [r[1] for r in rows]:
            rows = rows + [(missing, chosen)]
        if rows != [(box.itemText(i), box.itemData(i)) for i in range(box.count())]:
            box.clear()
            for title, name in rows:
                box.addItem(title, name)
        box.setCurrentIndex(box.findData(chosen))

    # ---- mic

    def show_mics(self, state):
        mic = self.settings["mic"]
        self._fill(self.mic, [(m["title"], m["name"]) for m in state["mics"]], mic, "Unplugged mic")
        for m in state["mics"]:
            if m["name"] == mic:
                if not self.mic_volume.isSliderDown() and not self.mic_later.isActive():
                    self._quiet(self.mic_volume, m["volume"], self.mic_text)
                self.show_mute(m["mute"])
        for w in (self.mic_volume, self.mute, self.clean, self.even, self.mic_eq_on, self.mic_test):
            w.setEnabled(bool(mic) and (w is not self.mic_test or not self.mic_busy))

    def show_mute(self, on):
        self.mute.setChecked(on)
        if self.tray:
            self.tray_mute.setChecked(on)

    def mic_source(self):
        """What other apps get by default: the processed mic when any processing is on."""
        return engine.MIC if engine.voice(self.settings) else self.settings["mic"]

    def show_meter(self, *_):
        """The mic is only listened to while its tab is showing. Nothing is
        watched while unplugged: the sound system would hand over another device."""
        target, mic = self.settings["target"], self.settings["mic"]
        if self.tabs.tabText(self.tabs.currentIndex()).startswith("Mic"):
            self.meter.watch(self.mic_source() if mic in self.plugged else None, True)
        else:
            self.meter.watch(target + ".monitor" if target in self.plugged else None)

    def change_mic(self, index):
        mic = self.mic.itemData(index)
        if mic != self.settings["mic"]:
            self.remember(mic=mic)
            self.use_mic()
            self.share_sidetone()

    def use_mic(self):
        """Point other apps at the chosen mic, reloading the sound if its processing changed."""
        sound, target, mic = self.sound(), self.settings["target"], self.settings["mic"]
        v, h = engine.voice(self.settings), engine.hear(self.settings)

        def work():
            if not v and mic:
                engine.set_default_mic(mic)
            if target and engine.config_devices() != engine.devices(target, v, h):
                engine.start(*sound, target, v, h)
            if v and target:
                engine.set_default_mic(engine.MIC)
        self.meter.watch(None)
        self.jobs.run("sound", work, lambda _: self.refresh())

    def apply_mic_volume(self):
        mic, value = self.settings["mic"], self.mic_volume.value()
        if mic:
            self.jobs.run("sound", lambda: engine.set_mic_volume(mic, value))

    def set_mute(self, on):
        mic = self.settings["mic"]
        if mic:
            self.show_mute(on)
            self.jobs.run("sound", lambda: engine.set_mic_mute(mic, on), lambda _: self.refresh())

    def set_clean(self, on):
        self.remember(mic_clean=on)
        self.use_mic()

    def set_even(self, on):
        self.remember(mic_even=on)
        self.use_mic()

    def toggle_mic_eq(self, on):
        self.remember(mic_eq_on=on)
        self.use_mic()

    def mic_eq_moved(self, *_):
        self.settings["mic_eq"] = [s.value() for s in self.mic_bands]
        self.settings["mic_master"] = self.mic_master.value()
        for s in self.mic_bands:
            s.value_label.setText(s.describe(s.value()))
        self.tone_later.start()

    def pick_mic_preset(self, name):
        if self.mic_master.value() in engine.MIC_MAKEUP.values():  # leave a level you chose yourself alone
            self._quiet(self.mic_master, engine.MIC_MAKEUP[name], self.mic_master_text)
        for s, value in zip(self.mic_bands, engine.MIC_PRESETS[name]):
            self._quiet(s, value)
        self.mic_eq_moved()
        if not self.mic_eq_on.isChecked() and any(engine.MIC_PRESETS[name]):
            self.mic_eq_on.setChecked(True)
            self.toggle_mic_eq(True)

    def test_mic(self):
        source = self.mic_source()
        handle, path = tempfile.mkstemp(suffix=".raw")
        os.close(handle)
        self.mic_busy = True
        self.mic_test.setEnabled(False)
        self.mic_hint.setText("Recording – say something…")

        def played(_):
            os.unlink(path)
            self.mic_busy = False
            self.mic_test.setEnabled(True)
            self.mic_hint.setText(MIC_HINT)

        def recorded(_):
            if self.quitting:
                return played(None)
            self.mic_hint.setText("Playing it back…")
            self.jobs.run("mic", lambda: engine.play_recording(path), played)
        self.jobs.run("mic", lambda: engine.record(source, path), recorded)

    # ---- output

    def show_mode(self, default):
        self.mode_now = default
        self.show_saved()
        self.modes.setExclusive(False)
        for sink, b in self.mode_buttons.items():
            b.setChecked(sink == default)
        self.modes.setExclusive(True)
        for sink, a in (self.tray_modes if self.tray else {}).items():
            a.setChecked(sink == default)
        if not engine.has_surround():
            self.mode_buttons[engine.SURROUND].setEnabled(False)
            self.test.setEnabled(False)
            self.heli.setEnabled(False)
        if not self.settings["target"]:
            self.mode_hint.setText("No headset found yet. Plug it in and switch it on, or pick an output above.")
        elif not self.testing and not self.heli_from:
            self.mode_hint.setText({
                engine.STEREO: "Pick 7.1 before you start a game that supports surround sound.",
                engine.SURROUND: "Choose 7.1 or surround in your game too. Movies with Dolby Digital sound play in "
                                 "surround as they are (Atmos plays without the height effects).",
            }.get(default, "Your sound is going somewhere else right now. Pick a mode to use your headset."))

    def set_mode(self, sink):
        self.show_mode(sink)
        self.jobs.run("sound", lambda: engine.set_default(sink), lambda _: self.refresh())

    def change_output(self, index):
        target = self.output.itemData(index)
        if target == self.settings["target"]:
            return
        fresh = not self.settings["target"]
        self.remember(target=target)
        sound, mic, h = self.sound(), engine.voice(self.settings), engine.hear(self.settings)

        def work():
            engine.start(*sound, target, mic, h)
            if fresh:
                engine.set_default(engine.STEREO)
        self.jobs.run("sound", work, lambda _: self.refresh())
        self.share_sidetone()

    def apply_volume(self):
        target, value = self.settings["target"], self.volume.value()
        if target:
            self.jobs.run("sound", lambda: engine.set_volume(target, value))

    def show_tone(self):
        for key, s in self.tones.items():
            self._quiet(s, round(self.settings["tone"][key]), s.value_label)
        name = engine.preset_name(self.settings["tone"])
        for n, b in self.presets.items():
            b.setChecked(n == name)

    def tone_moved(self):
        self.settings["tone"] = {k: s.value() for k, s in self.tones.items()}
        self.show_tone()
        self.tone_later.start()

    def pick_preset(self, name):
        self.settings["tone"] = dict(engine.PRESETS[name])
        self.show_tone()
        self.tone_later.start()

    def eq_moved(self):
        self.settings["eq"] = [s.value() for s in self.bands]
        self.settings["eq_on"] = self.eq_on.isChecked()
        for s in self.bands:
            s.value_label.setText(s.describe(s.value()))
        self.tone_later.start()

    def reset_eq(self):
        for s in self.bands:
            self._quiet(s, 0)
        self._quiet(self.master, 0, self.master_text)
        self.settings["master"] = 0
        self.eq_moved()

    def master_moved(self, value):
        self.settings["master"] = value
        self.tone_later.start()

    def too_loud(self, over):
        # Give each change time to be heard before judging again.
        now = time.monotonic()
        if self.settings["auto"] and now - self.turned_down > 0.7 and not self.master.isSliderDown():
            self.turned_down = now
            self.master.setValue(self.master.value() - max(1, math.ceil(over)))

    def sound(self):
        """The tone, equaliser and master as they should be heard now."""
        eq = self.settings["eq"] if self.settings["eq_on"] else [0] * len(engine.BANDS)
        return dict(self.settings["tone"]), list(eq), self.settings["master"]

    def apply_tone(self):
        self.remember()
        self.show_saved()
        sound, target, mic = self.sound(), self.settings["target"], engine.voice(self.settings)
        h = engine.hear(self.settings)
        if target:
            self.jobs.run("sound", lambda: engine.set_tone(*sound, target, mic, h))

    # ---- saved presets

    def saved_kind(self):
        text = self.tabs.tabText(self.tabs.currentIndex())
        return "mic" if text.startswith("Mic") else None if text == "Lights" else "sound"

    def current_preset(self, kind):
        if kind == "mic":
            return engine.mic_preset(self.settings)
        surround = {engine.STEREO: False, engine.SURROUND: True}.get(self.mode_now)
        return engine.sound_preset(self.settings, surround)

    def matching(self, kind):
        """The saved preset in use right now, if nothing has been changed since."""
        now = self.current_preset(kind)
        return next((n for n, p in self.settings["saved"][kind].items() if p == now), None)

    def show_saved(self, *_):
        kind = self.saved_kind()
        for w in (self.saved_box, self.save_button, self.delete_button):
            w.setEnabled(bool(kind))
        if not kind or self.saved_box.view().isVisible():
            return
        self.saved_name.setText("My mic presets" if kind == "mic" else "My sound presets")
        names = sorted(self.settings["saved"][kind], key=str.lower)
        if names != [self.saved_box.itemText(i) for i in range(self.saved_box.count())]:
            self.saved_box.clear()
            self.saved_box.addItems(names)
        self.saved_box.setPlaceholderText("Changed since you last saved" if names else "None yet: press Save as…")
        name = self.matching(kind)
        self.saved_box.setCurrentIndex(self.saved_box.findText(name) if name else -1)
        self.saved_box.setEnabled(bool(names))
        self.delete_button.setEnabled(bool(name))

    def fill_tray(self):
        if self.tray:
            for kind, menu in self.tray_saved.items():
                menu.clear()
                for name in sorted(self.settings["saved"][kind], key=str.lower):
                    menu.addAction(name.replace("&", "&&"), lambda k=kind, n=name: self.use_saved(k, n))
                menu.setEnabled(bool(self.settings["saved"][kind]))

    def save_preset(self):
        kind = self.saved_kind()
        name, ok = QInputDialog.getText(self, "Save preset", "Name for this " + (
            "mic preset:" if kind == "mic" else "sound preset (tone, EQ, Master, and stereo or 7.1):"))
        name = name.strip()[:40]
        if not ok or not name:
            return
        if name in self.settings["saved"][kind] and QMessageBox.question(
                self, "Save preset", f"Replace your “{name}” preset?") != QMessageBox.StandardButton.Yes:
            return
        self.settings["saved"][kind][name] = self.current_preset(kind)
        self.saved_changed()

    def delete_preset(self):
        kind, name = self.saved_kind(), self.saved_box.currentText()
        if name and QMessageBox.question(self, "Delete preset", f"Delete your “{name}” preset?"
                                         ) == QMessageBox.StandardButton.Yes:
            self.settings["saved"][kind].pop(name, None)
            self.saved_changed()

    def saved_changed(self):
        self.remember()
        self.fill_tray()
        self.show_saved()

    def use_saved(self, kind, name):
        preset = json.loads(json.dumps(self.settings["saved"][kind].get(name)))
        if not preset:
            return
        surround = preset.pop("surround", None)
        self.settings.update(preset)
        self.show_settings()
        self.tone_later.start()
        if kind == "mic":
            self.use_mic()
        elif surround is not None and (engine.has_surround() or not surround):
            self.set_mode(engine.SURROUND if surround else engine.STEREO)

    def show_settings(self):
        """Move every control to match the settings."""
        s = self.settings
        for sliders, values in ((self.bands, s["eq"]), (self.mic_bands, s["mic_eq"])):
            for slider, value in zip(sliders, values):
                self._quiet(slider, round(value), slider.value_label)
        self._quiet(self.master, round(s["master"]), self.master_text)
        self._quiet(self.mic_master, round(s["mic_master"]), self.mic_master_text)
        for box, value in ((self.eq_on, s["eq_on"]), (self.mic_eq_on, s["mic_eq_on"]), (self.clean, s["mic_clean"]), (self.even, s["mic_even"]),
                           (self.auto, s["auto"]), (self.tray_box, s["tray"])):
            box.blockSignals(True)
            box.setChecked(bool(value))
            box.blockSignals(False)
        self.show_tone()
        self.show_saved()

    def restore_backup(self):
        found = {}
        for path in engine.backups():
            when = time.strptime(path.stem, "settings-%Y%m%d-%H%M%S")
            found[time.strftime("%A %d %B, %H:%M:%S", when)] = path
        if not found:
            QMessageBox.information(self, NAME, "No backups yet. One is made as you change things.")
            return
        when, ok = QInputDialog.getItem(self, "Restore a backup", "Go back to all your settings from:",
                                        list(found), 0, False)
        if ok:
            self.go_back(found[when])

    def go_back(self, path):
        try:
            engine.write(engine.SETTINGS, json.dumps(self.settings, indent=1))
            engine.restore(path)
        except (OSError, ValueError) as e:
            self.show_error(e)
            return
        target, mic = self.settings["target"], self.settings["mic"]
        self.settings = engine.load_settings()
        # The headset picked now stays picked: an old backup may name one that's gone.
        self.settings.update(target=target, mic=mic, lights=lights.clean(self.settings["lights"]))
        self._quiet(self.light_level, self.settings["lights"]["brightness"], self.light_level.value_label)
        self._quiet(self.light_speed, self.settings["lights"]["speed"], self.light_speed.value_label)
        self.show_light_choice()
        self.show_settings()
        self.fill_tray()
        self.remember()
        self.show_lights.apply(self.settings["lights"])
        self.use_mic()
        self.tone_later.start()

    # ---- 7.1 test

    def toggle_test(self):
        if self.testing:
            self.testing = False
            self.test.setEnabled(False)
            return
        self.testing = True
        self.heli.setEnabled(False)
        self.test.setText("Stop")
        self._test_step(0)

    def toggle_heli(self):
        if self.heli_from:
            self.heli.setEnabled(False)
            self.heli_stop.set()
            return
        self.heli_stop.clear()
        self.heli_from = time.monotonic() + 0.6  # it takes a moment to make the sound
        self.test.setEnabled(False)
        self.heli.setText("Stop")
        self.heli_clock.start()
        self.jobs.run("test", lambda: demo.play(self.heli_stop), self.heli_done)

    def show_heli(self):
        self.mode_hint.setText(f"Helicopter: {demo.place(max(0, time.monotonic() - self.heli_from))}")

    def heli_done(self, _):
        self.heli_clock.stop()
        self.heli_from = None
        self.heli.setText("Helicopter")
        self.heli.setEnabled(True)
        self.test.setEnabled(True)
        self.refresh()

    def _test_step(self, i):
        if not self.testing or i >= len(engine.SPEAKERS):
            self.testing = False
            self.test.setText("Test 7.1")
            self.test.setEnabled(True)
            self.heli.setEnabled(True)
            self.refresh()
            return
        channel, name = engine.SPEAKERS[i]
        self.mode_hint.setText(f"Playing: {name}")
        self.jobs.run("test", lambda: engine.play_speaker(channel), lambda _: self._test_step(i + 1))

    # ---- headset

    def refresh_device(self):
        self.jobs.run("device", lambda: (device.status(), self.show_lights.lamp.connect()), self.show_device)

    def show_device(self, found):
        d, colors = found or (None, False)
        self.device, self.colors = d, colors
        self.light_controls.setVisible(colors)
        self.no_lights.setVisible(not colors)
        self.no_lights.setText(self.why_no_lights(d))
        answering = bool(d and d["battery"] is not None)
        if colors and not self.seen:
            self.show_lights.apply(self.settings["lights"])
        elif colors:
            self.show_lights.again(answering and not self.answering)
        self.seen, self.answering = colors, answering
        self.title.setText(d["name"] if d else "Headset sound")
        text = ""
        if d and d["battery"] is not None:
            text = f"Battery {d['battery']}%"
            if d["charging"]:
                text += ", charging"
            elif d["minutes"]:
                text += f", about {round(d['minutes'] / 60)} h left"
        self.battery.setText(text)
        if self.tray:
            self.tray.setToolTip(NAME + (f"\n{text}" if text else ""))
        self.show_extras()

    def separate_mic(self):
        """A mic that isn't part of the headset, so the PC has to play it back."""
        s = self.settings
        return bool(s["mic"] and s["target"] and not engine.built_in_mic(s["mic"], s["target"]))

    def show_extras(self):
        can = self.device["can"] if self.device else set()
        separate = self.separate_mic()
        hear, lamps = separate or "CAP_SIDETONE" in can, "CAP_LIGHTS" in can and not self.colors
        for w in (self.sidetone, self.sidetone_text, self.sidetone_name):
            w.setVisible(hear)
        self.sidetone_hint.setVisible(separate)
        for w in (*self.lights, self.lights_name):
            w.setVisible(lamps)
        self.extras.setVisible(hear or lamps)

    @staticmethod
    def why_no_lights(d):
        if lights.present():
            return ("Your headset has colour lights, but the app isn't allowed to control them, or it isn't answering. "
                    "Check it's switched on. If it is, unplug its USB dongle, plug it back in and wait a few seconds.")
        if d and "CAP_LIGHTS" in d["can"]:
            return f"The {d['name']} can only turn its lights on and off here. Use the Lights buttons further up."
        who = f"The {d['name']} doesn't have lights this app can control." if d else "No headset with colour lights found."
        return f"{who} Many headsets don't have any. Colours are set up for the Logitech G933, G935, G633, G635 and G733."

    def show_light_choice(self):
        s = self.settings["lights"]
        for mode, b in self.light_modes.items():
            b.setChecked(mode == s["mode"])
        color = QColor(*s["color"])
        ink = "#000000" if color.red() * 3 + color.green() * 6 + color.blue() > 1300 else "#ffffff"
        for code, b in self.swatches.items():
            on = code == color.name()
            dark = QColor(code).red() * 3 + QColor(code).green() * 6 + QColor(code).blue() <= 1300
            b.setText("✓" if on else "")
            b.setStyleSheet(f"background: {code}; color: {'white' if dark else 'black'}; font-weight: bold; "
                            f"border: {'3px solid ' + theme.TEXT if on else '1px solid ' + theme.EDGE}; "
                            "border-radius: 7px; padding: 0;")
        name = next((n for n, c in COLORS.items() if c == color.name()), color.name())
        note = {None: " – not in use yet", "off": " – lights are off", "cycle": " – not used by Colour cycle"}
        self.chosen.setText(f"Your colour: {name}{note.get(s['mode'], '')}")
        self.chosen.setStyleSheet(f"background: {color.name()}; color: {ink}; font-weight: bold; "
                                  f"border: 1px solid {theme.EDGE}; border-radius: 7px;")
        self.light_speed.setEnabled(s["mode"] in ("breathe", "flash", "cycle"))
        self.light_hint.setText({
            None: "Pick a mode to take over the headset's lights.",
            "flash": "The app does the flashing, so keep it open or in the tray.",
            "sound": "The app does this one, so keep it open or in the tray. It uses more battery than the others.",
            "cycle": "Runs through every colour, so your colour and brightness don't apply.",
        }.get(s["mode"], "Lights use battery. Turn them off or down to make it last longer."))

    def change_lights(self, **changes):
        self.settings["lights"] = {**self.settings["lights"], **changes}
        self.show_light_choice()
        self.apply_lights()

    def apply_lights(self):
        self.settings["lights"].update(brightness=self.light_level.value(), speed=self.light_speed.value())
        self.remember()
        self.show_lights.apply(self.settings["lights"])

    def pick_color(self, color):
        mode = self.settings["lights"]["mode"]
        self.change_lights(color=[color.red(), color.green(), color.blue()],
                           mode="solid" if mode in (None, "off", "cycle") else mode)

    def choose_color(self):
        color = QColorDialog.getColor(QColor(*self.settings["lights"]["color"]), self, "Headset colour")
        if color.isValid():
            self.pick_color(color)

    def apply_sidetone(self):
        value = self.sidetone.value()
        self.remember(sidetone=value)
        if self.separate_mic():
            self.use_hear()
        else:
            self.jobs.run("device", lambda: device.set_sidetone(value))

    def use_hear(self):
        """Set the PC's own version of sidetone, reloading the sound only to add or remove it."""
        sound, target, v = self.sound(), self.settings["target"], engine.voice(self.settings)
        h = engine.hear(self.settings)

        def work():
            same = engine.config_devices() == engine.devices(target, v, h)
            (engine.set_tone if same else engine.start)(*sound, target, v, h)
        self.jobs.run("sound", work)

    def share_sidetone(self):
        """After a change of mic: the headset's own mic is only heard when it's the one in use."""
        value, separate = self.settings["sidetone"], self.separate_mic()
        self.show_extras()
        if value is None or not self.device or "CAP_SIDETONE" not in self.device["can"]:
            return

        def work():
            try:
                device.set_sidetone(0 if separate else value)
            except RuntimeError:
                if not separate:
                    raise
        self.jobs.run("device", work)

    # ---- window

    def remember(self, **changes):
        self.settings.update(changes)
        try:
            engine.save_settings(self.settings)
        except OSError as e:
            self.show_error(e)

    def change_login(self, on):
        try:
            engine.set_start_at_login(on, os.path.abspath(sys.argv[0]))
        except OSError as e:
            self.show_error(e)
            self.login_box.blockSignals(True)
            self.login_box.setChecked(engine.starts_at_login())
            self.login_box.blockSignals(False)

    def report_problem(self):
        """Everything is shown first. The user sends it, from their own browser."""
        box = QDialog(self, windowTitle="Report a problem")
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        v = QVBoxLayout(box)
        v.addWidget(QLabel("What happened, and what did you expect?"))
        story = QPlainTextEdit(tabChangesFocus=True)
        v.addWidget(story, 2)
        v.addWidget(QLabel("These details help to fix it. Change or delete anything you don't want to share:"))
        mode = "7.1" if self.mode_buttons[engine.SURROUND].isChecked() else "Stereo"
        info = QPlainTextEdit(report.details(self.device, mode, self.colors), tabChangesFocus=True)
        v.addWidget(info, 3)
        v.addWidget(self._named(QLabel("Nothing has been sent yet. GitHub opens in your browser with this filled in, and "
                                       "you send it from there. You need a free GitHub account, and reports are public.",
                                       wordWrap=True), "hint"))
        row = QHBoxLayout()
        row.addStretch(1)
        copy, go = QPushButton("Copy"), QPushButton("Open on GitHub")
        copy.clicked.connect(lambda: (QApplication.clipboard().setText(
            report.body(story.toPlainText(), info.toPlainText())), copy.setText("Copied")))
        go.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromEncoded(report.link(story.toPlainText(), info.toPlainText()).encode())))
        row.addWidget(copy)
        row.addWidget(go)
        v.addLayout(row)
        box.resize(min(640, self.screen().availableGeometry().width()), 560)
        box.open()
        story.setFocus()
        self.report_box = box

    def show_error(self, e):
        report.note(e)
        print(f"{NAME}: {e}", file=sys.stderr)
        self.message.setText(f"Something went wrong: {e}")
        self.message.show()
        self.error_over.start()

    def bring_up(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        self.refresh()

    def closeEvent(self, event):
        if self.tray and self.settings["tray"] and not self.quitting:
            event.ignore()
            self.hide()
            return
        event.accept()
        self.quit()

    def quit(self):
        if self.quitting:
            return
        self.quitting = True
        self.testing = False
        self.heli_stop.set()
        for later in (self.tone_later, self.volume_later, self.sidetone_later, self.mic_later, self.light_later):
            if later.isActive():
                later.stop()
                later.timeout.emit()
        self.poll.stop()
        self.battery_poll.stop()
        self.meter.stop()
        self.show_lights.stop()
        self.jobs.stop()
        QApplication.processEvents()
        self.jobs.stop()
        QApplication.quit()


def main():
    p = argparse.ArgumentParser(prog="headset-deck", description="Tone, 7.1 and controls for your headset.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--hidden", action="store_true", help="start in the tray")
    args = p.parse_args()

    app = QApplication(sys.argv[:1])
    app.setApplicationName("headset-deck")
    app.setApplicationDisplayName(NAME)
    app.setDesktopFileName("headset-deck")
    theme.apply(app)
    app.setQuitOnLastWindowClosed(False)
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    # One copy only: a second launch brings the first one's window up.
    channel = f"headset-deck-{os.getuid()}-{engine.PREFIX}"
    other = QLocalSocket()
    other.connectToServer(channel)
    if other.waitForConnected(300):
        other.write(b"show")
        other.waitForBytesWritten(1000)
        return 0
    QLocalServer.removeServer(channel)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    server.listen(channel)

    def crashed(kind, error, trace):
        report.note("".join(traceback.format_exception(kind, error, trace))[-600:])
        sys.__excepthook__(kind, error, trace)
    sys.excepthook = crashed
    window = Window()

    def called():
        while c := server.nextPendingConnection():
            c.disconnected.connect(c.deleteLater)
            window.bring_up()
    server.newConnection.connect(called)
    def start_hidden(tries=30):
        """At login the panel can take a while to offer a tray. Show the window if it never does."""
        if window.tray or window.isVisible():
            return
        window._build_tray()
        if not window.tray:
            if tries:
                QTimer.singleShot(1000, lambda: start_hidden(tries - 1))
            else:
                window.show()
    if args.hidden:
        start_hidden()
    else:
        window.show()
    return app.exec()
