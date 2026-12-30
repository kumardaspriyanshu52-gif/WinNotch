"""WinNotch - theme, fonts, colours and global QSS.

Colours follow OpenPixel's "Liquid Glass" surface theme (the Dynamic Island
this notch is modelled on):

    Fill        translucent cool glass (blurred desktop + adaptive scrim)
    Edge        rgba(255, 255, 255, 0.27)  crisp thin white rim
    Accent      #FFFFFF                    white accent, white text
    TextPrimary #F4F2EE  (warm paper white)
    TextMuted   #CECBC4
    TextFaint   #A2A09A
    card fill   rgba(255, 255, 255, 0.07)  translucent white glass tiles
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QGradient, QLinearGradient, QPen

# ------------------------------------------------------------------ colours
BG = "#0B0B0C"
INK = "#0C0C0E"        # dark ink used on white pills / selected chips
TEXT = "#F4F2EE"
TEXT_SOFT = "#DAD7D0"
MUTED = "#CECBC4"
DIM = "#A2A09A"
ACCENT_A = "#FFFFFF"
ACCENT_B = "#FFFFFF"
ACCENT_C = "#D9D6CF"
ACCENT_D = "#FFFFFF"
GREEN = "#30D158"
AMBER = "#FF9F0A"
RED = "#FF453A"
BLUE = "#0A84FF"
CARD_BG = "rgba(255,255,255,0.07)"
CARD_BG_HOVER = "rgba(255,255,255,0.12)"
CARD_BORDER = "rgba(255,255,255,0.14)"

# ------------------------------------------------------------------ OpenPixel "Liquid Glass" tokens
GLASS_HOVER = QColor(255, 255, 255, 52)      # hover glass fill (white 0.20)
GLASS_PRESSED = QColor(255, 255, 255, 28)    # pressed fill
GLASS_EDGE = QColor(255, 255, 255, 68)       # rgba(255,255,255,0.27) edge
GLASS_SCRIM = (10, 11, 15)                   # adaptive legibility veil colour
GLASS_IDLE_TINT = QColor(255, 255, 255, 8)   # resting glass strip tint
CARD_FILL = QColor(255, 255, 255, 18)        # ~7% white tile
CARD_FILL_STRONG = QColor(255, 255, 255, 26)
CARD_FILL_HOVER = QColor(255, 255, 255, 40)
HAIRLINE = QColor(255, 255, 255, 22)

# Outer rim: 1.05 px white gradient, brighter at the top (alpha 108 -> 78).
LIQUID_BORDER_STOPS = [
    (0.00, "#6CFFFFFF"),
    (1.00, "#4EFFFFFF"),
]
INNER_BEVEL_STOPS = LIQUID_BORDER_STOPS
# Subtle translucent rim for cards / chips / toasts inside the glass.
LIQUID_ELEMENT_BORDER_STOPS = [
    (0.00, "#3DFFFFFF"),
    (0.50, "#24FFFFFF"),
    (1.00, "#1AFFFFFF"),
]


def liquid_gradient(stops):
    """Vertical gradient mapped to the bounding box of whatever is painted with it."""
    g = QLinearGradient(0.0, 0.0, 0.0, 1.0)
    g.setCoordinateMode(QGradient.CoordinateMode.ObjectBoundingMode)
    for off, col in stops:
        g.setColorAt(off, QColor(col))
    return g


def liquid_border_pen(width: float = 1.5, stops=None) -> QPen:
    """Pen that strokes a path with the white glass rim gradient."""
    return QPen(QBrush(liquid_gradient(stops or LIQUID_BORDER_STOPS)), width)


# ------------------------------------------------------------------ icon glyphs (Segoe Fluent Icons / MDL2 Assets)
ICON = {
    "menu": "\uE700", "wifi": "\uE701", "bluetooth": "\uE702", "broadcast": "\uE704",
    "shield": "\uE705", "brightness": "\uE706", "sun": "\uE706", "chevron_down": "\uE70D",
    "edit": "\uE70F", "plus": "\uE710", "close": "\uE711", "more": "\uE712",
    "settings": "\uE713", "video": "\uE714", "pin": "\uE718", "unpin": "\uE77A",
    "filter": "\uE71C", "list": "\uE71D", "apps": "\uE71D", "mic": "\uE720",
    "search": "\uE721", "camera": "\uE722", "send": "\uE724", "refresh": "\uE72C",
    "lock": "\uE72E", "forward": "\uE72A", "back": "\uE72B", "check": "\uE73E",
    "fullscreen": "\uE740", "trash": "\uE74D", "delete": "\uE74D", "save": "\uE74E",
    "mute": "\uE74F", "volume": "\uE767", "play": "\uE768", "pause": "\uE769",
    "chevron_left": "\uE76B", "chevron_right": "\uE76C", "globe": "\uE774",
    "history": "\uE777", "stopwatch": "\uE783", "calendar": "\uE787", "upload": "\uE78B",
    "stop": "\uE71A", "warning": "\uE7BA", "copy": "\uE7C4", "power": "\uE7E8",
    "people": "\uE7EE", "bell": "\uE7ED", "headphones": "\uE7F6", "monitor": "\uE7F4",
    "laptop": "\uE7F8", "clock": "\uE823", "battery": "\uE83F", "prev": "\uE892",
    "next": "\uE893", "download": "\uE896", "sync": "\uE895", "open": "\uE8A7",
    "list2": "\uE8A1", "file": "\uE8A5", "files": "\uE8A5", "doc": "\uE8A5",
    "folder": "\uE8B7", "home": "\uE80F", "message": "\uE8BD", "chat": "\uE8BD",
    "photo": "\uE8B9", "image": "\uE91B", "music": "\uE8D6", "palette": "\uE790",
    "picture": "\uE91B", "phone": "\uE8EA", "bolt": "\uE945", "zap": "\uE945",
    "cpu": "\uE950", "chip": "\uE950", "pulse": "\uE9D9", "sliders": "\uE9E9",
    "bulb": "\uEA80", "graph": "\uE9D2", "archive": "\uE7C3", "grip": "\uE712",
    "grid": "\uF0E2", "terminal": "\uE756", "command": "\uE756", "loop": "\uE8EE",
    "mic_on": "\uE720", "mic_off": "\uE720", "speaker": "\uE767", "volume_x": "\uE74F",
    "moon": "\uE708", "focus": "\uE7ED", "night": "\uE708", "code": "\uE943",
    "robot": "\uE99A", "memory": "\uE964", "trackpad": "\uE962", "up": "\uE74A",
    "down": "\uE74B", "qr": "\uE8B0", "link": "\uE71B", "speaker_test": "\uE767",
    "quote": "\uE8BD", "expand": "\uE740", "shrink": "\uE73F",
    "star": "\uE734", "star_fill": "\uE735", "pin_fill": "\uE840",
    "scissors": "\uE8C6", "crop": "\uE7A8", "record": "\uE7C8",
    "arrow_left": "\uE72B", "people_alt": "\uE716", "volume_low": "\uE993",
}

ICON_FAMILIES = ["Segoe Fluent Icons", "Segoe MDL2 Assets"]
TEXT_FAMILIES = ["Geist", "Segoe UI Variable Display", "Segoe UI Variable Text", "Segoe UI", "Arial"]
MONO_FAMILIES = ["Geist Mono", "Cascadia Mono", "Consolas", "Courier New"]

_FONTS_LOADED = False


def register_fonts() -> None:
    """Registers bundled Geist / Geist Mono fonts with Qt (best effort)."""
    global _FONTS_LOADED
    if _FONTS_LOADED:
        return
    _FONTS_LOADED = True
    try:
        fdir = Path(__file__).resolve().parent / "assets" / "fonts"
        if fdir.is_dir():
            for p in sorted(fdir.glob("*.ttf")):
                QFontDatabase.addApplicationFont(str(p))
    except Exception:
        pass


def ui_font(size, weight=QFont.Weight.Normal, italic=False):
    f = QFont()
    f.setFamilies(TEXT_FAMILIES)
    f.setPixelSize(max(1, int(round(size))))
    f.setWeight(weight)
    f.setItalic(italic)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def mono_font(size, weight=QFont.Weight.Normal):
    f = QFont()
    f.setFamilies(MONO_FAMILIES)
    f.setPixelSize(max(1, int(round(size))))
    f.setWeight(weight)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def icon_font(size, weight=QFont.Weight.Normal):
    f = QFont()
    f.setFamilies(ICON_FAMILIES)
    f.setPixelSize(max(1, int(round(size))))
    f.setWeight(weight)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def glyph(code_key_or_char, size, color=None):
    """Return the icon character for a key (or pass a raw character)."""
    return ICON.get(code_key_or_char, code_key_or_char)


def qcolor(value, alpha=None):
    """Build a QColor from a hex string / QColor and optionally override alpha (0-255)."""
    c = QColor(value) if not isinstance(value, QColor) else QColor(value)
    if alpha is not None:
        c.setAlpha(int(max(0, min(255, alpha))))
    return c


def mix_hex(c1, c2, t):
    """Blend two hex colours and return a hex string."""
    a, b = QColor(c1), QColor(c2)
    t = max(0.0, min(1.0, t))
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    ).name()


def rgba(r: int, g: int, b: int, a: int = 255) -> QColor:
    return QColor(int(r), int(g), int(b), int(max(0, min(255, a))))


# ------------------------------------------------------------------ global QSS
PAGE_QSS = """
* { font-family: "Geist", "Segoe UI Variable Display", "Segoe UI", Arial; }
QLabel { color: #F4F2EE; background: transparent; }
QLabel#muted { color: #CECBC4; }
QLabel#dim { color: #A2A09A; }
QFrame#card {
    background: rgba(255,255,255,0.07);
    border: 1px solid rgba(255,255,255,0.14);
    border-radius: 16px;
}
QPushButton { outline: none; }
QSlider { min-height: 18px; }
QSlider::groove:horizontal {
    height: 4px; background: rgba(255,255,255,0.20); border-radius: 2px;
}
QSlider::sub-page:horizontal { background: #F4F2EE; border-radius: 2px; }
QSlider::handle:horizontal {
    width: 12px; height: 12px; margin: -4px 0; border-radius: 6px;
    background: #FFFFFF; border: none;
}
QSlider::handle:horizontal:hover {
    width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: #FFFFFF;
}
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QAbstractScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 6px; margin: 0; }
QScrollBar::handle:vertical { background: rgba(255,255,255,0.22); border-radius: 3px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: rgba(255,255,255,0.34); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 6px; margin: 0; }
QScrollBar::handle:horizontal { background: rgba(255,255,255,0.22); border-radius: 3px; min-width: 24px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QLineEdit, QPlainTextEdit, QTextEdit {
    background: rgba(255,255,255,0.07);
    color: #F4F2EE;
    border: 1px solid rgba(255,255,255,0.14);
    border-radius: 14px;
    padding: 7px 12px;
    selection-background-color: rgba(255,255,255,0.25);
    selection-color: #FFFFFF;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus { border: 1px solid rgba(255,255,255,0.34); background: rgba(255,255,255,0.10); }
QLineEdit::placeholder { color: #A2A09A; }
QListWidget { background: transparent; border: none; outline: none; color: #F4F2EE; }
QListWidget::item { border-radius: 10px; padding: 6px; }
QListWidget::item:hover { background: rgba(255,255,255,0.08); }
QListWidget::item:selected { background: rgba(255,255,255,0.14); color: #FFFFFF; }
QComboBox {
    background: rgba(255,255,255,0.08); color: #F4F2EE; border: 1px solid rgba(255,255,255,0.16);
    border-radius: 12px; padding: 4px 10px;
}
QComboBox QAbstractItemView { background: #16171B; color: #F4F2EE; selection-background-color: rgba(255,255,255,0.14); border: 1px solid rgba(255,255,255,0.14); outline: none; }
QMenu {
    background: #16171B; color: #F4F2EE; border: 1px solid rgba(255,255,255,0.14);
    border-radius: 10px; padding: 6px;
}
QMenu::item { padding: 7px 22px 7px 14px; border-radius: 6px; }
QMenu::item:selected { background: rgba(255,255,255,0.12); }
QMenu::separator { height: 1px; background: rgba(255,255,255,0.10); margin: 5px 8px; }
QInputDialog, QMessageBox, QFileDialog, QDialog { background: #15161A; color: #F4F2EE; }
QInputDialog QLabel, QMessageBox QLabel { color: #F4F2EE; }
QDialog QPushButton, QMessageBox QPushButton {
    background: rgba(255,255,255,0.10); color: #F4F2EE; border: 1px solid rgba(255,255,255,0.16);
    border-radius: 12px; padding: 6px 16px; min-width: 70px;
}
QDialog QPushButton:hover, QMessageBox QPushButton:hover { background: rgba(255,255,255,0.18); }
QDialog QPushButton:default, QMessageBox QPushButton:default { background: #F4F2EE; color: #0C0C0E; }
QToolTip { background: #16171C; color: #EDEDF2; border: 1px solid rgba(255,255,255,0.14); padding: 4px 8px; }
"""
