"""The look of the app: colours, stylesheet and logo."""
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPalette, QPixmap

BACK, CARD, WELL, EDGE = "#0e1319", "#171e27", "#0b0f14", "#2b3644"
TEXT, SOFT, OFF = "#e8eef5", "#98a7b8", "#5d6b7b"
ACCENT, ACCENT_LIT, INK, BOLT = "#1fb6ff", "#63cdff", "#04131d", "#ff8a1f"

STYLE = f"""
QMainWindow, QDialog, QMessageBox {{ background: {BACK}; }}
QToolTip {{ background: {CARD}; color: {TEXT}; border: 1px solid {EDGE}; padding: 4px; }}
QLabel#brand {{ font-size: 24px; font-weight: 800; }}
QLabel#maker {{ color: {BOLT}; font-size: 11px; font-weight: 700; letter-spacing: 2px; }}
QLabel#tagline, QLabel#hint {{ color: {SOFT}; }}
QLabel#device {{ font-weight: 700; }}
QLabel#battery {{ color: {ACCENT_LIT}; }}
QLabel#footer {{ color: {SOFT}; font-size: 11px; }}
QLabel#error {{ color: #ff8f93; }}
QFrame#line {{ background: {EDGE}; border: none; max-height: 1px; }}
QGroupBox, QFrame#card {{ background: {CARD}; border: 1px solid {EDGE}; border-radius: 10px; }}
QGroupBox {{ padding: 30px 6px 4px 6px; font-weight: 700; }}
QGroupBox::title {{ subcontrol-origin: border; subcontrol-position: top left; left: 14px; top: 9px; color: {SOFT}; }}
QPushButton {{ background: #222c38; border: 1px solid {EDGE}; border-radius: 7px; padding: 6px 13px; }}
QPushButton:hover {{ background: #2b3847; border-color: #40536a; }}
QPushButton:pressed {{ background: #1a222c; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton:checked {{ background: {ACCENT}; border-color: {ACCENT}; color: {INK}; font-weight: 700; }}
QPushButton:checked:hover {{ background: {ACCENT_LIT}; }}
QPushButton:disabled {{ background: #161c24; color: {OFF}; border-color: #222b36; }}
QTabWidget::pane {{ background: {CARD}; border: 1px solid {EDGE}; border-radius: 10px; top: -1px; }}
QTabWidget::tab-bar {{ left: 8px; }}
QTabBar::tab {{ background: transparent; color: {SOFT}; padding: 8px 18px; border-bottom: 3px solid transparent; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar::tab:selected {{ color: {TEXT}; font-weight: 700; border-bottom-color: {ACCENT}; }}
QSlider:horizontal {{ min-height: 20px; }}
QSlider:vertical {{ min-width: 20px; }}
QSlider::groove:horizontal {{ height: 6px; background: #2a3543; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -5px 0; border-radius: 8px; background: {TEXT}; }}
QSlider::groove:vertical {{ width: 6px; background: #2a3543; border-radius: 3px; }}
QSlider::add-page:vertical {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::sub-page:vertical {{ background: #2a3543; border-radius: 3px; }}
QSlider::handle:vertical {{ height: 16px; width: 16px; margin: 0 -5px; border-radius: 8px; background: {TEXT}; }}
QSlider::handle:hover, QSlider::handle:focus {{ background: {BOLT}; }}
QSlider::sub-page:horizontal:disabled, QSlider::add-page:vertical:disabled {{ background: #3a4654; }}
QSlider::handle:disabled {{ background: {OFF}; }}
"""


def palette():
    p, role = QPalette(), QPalette.ColorRole
    for r, c in ((role.Window, BACK), (role.WindowText, TEXT), (role.Base, WELL), (role.AlternateBase, CARD),
                 (role.Text, TEXT), (role.Button, "#222c38"), (role.ButtonText, TEXT), (role.BrightText, "#ffffff"),
                 (role.ToolTipBase, CARD), (role.ToolTipText, TEXT), (role.PlaceholderText, SOFT),
                 (role.Highlight, ACCENT), (role.HighlightedText, INK), (role.Link, ACCENT_LIT), (role.Mid, EDGE)):
        p.setColor(r, QColor(c))
    for r in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, r, QColor(OFF))
    return p


def draw_logo(size):
    """The CaptinAI girl in our headphones (made by art/make_logo.py), closer up when tiny."""
    picture = QImage(str(Path(__file__).with_name("logo-small.png" if size <= 48 else "logo.png")))
    return picture.scaled(size, size, mode=Qt.TransformationMode.SmoothTransformation)


def icon():
    out = QIcon()
    for size in (16, 22, 24, 32, 48, 64, 128, 256):
        out.addPixmap(QPixmap.fromImage(draw_logo(size)))
    return out


def apply(app):
    app.setStyle("Fusion")
    app.setPalette(palette())
    boxes = palette()  # Fusion outlines tick boxes in a darker shade of Window, which vanishes on black
    boxes.setColor(QPalette.ColorRole.Window, QColor("#8fa3b8"))
    boxes.setColor(QPalette.ColorRole.Base, QColor("#222c38"))
    app.setPalette(boxes, "QCheckBox")
    app.setStyleSheet(STYLE)


if __name__ == "__main__":  # used by install.sh: draw the menu icon into a file
    sys.exit(0 if draw_logo(256).save(sys.argv[1], "PNG") else 1)
