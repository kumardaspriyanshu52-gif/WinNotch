"""Core panes (part C): Widgets (grid / tabs, pinned detail, reminders)."""
from __future__ import annotations

import datetime as _dt
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import QLineEdit, QWidget

from pane_kit import clear_layout, lbl, scroll_area, tracked_lbl
from pages_a import ElideLabel
from theme import (
    AMBER, DIM, GREEN, MUTED, RED, TEXT, mono_font, ui_font,
)
from widgets import (
    EmptyHint, IconButton, PillButton, draw_glyph, draw_tracked, elide, paint_card, prep_painter,
)

WHITE = QColor(244, 242, 238)
DARK = QColor(12, 12, 14)
DIM_C = QColor(162, 160, 154)
MUTED_C = QColor(206, 203, 196)

WIDGET_KEYS = ("clock", "network", "calendar", "countdown")
WIDGET_LABELS = {"clock": "Clock", "network": "Network", "calendar": "Calendar", "countdown": "Countdown"}


def _fmt_remaining(sec: float) -> str:
    s = max(0, int(sec))
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return f"{d}d {h:02d}:{m:02d}:{s:02d}"
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _fmt_left_words(sec: float) -> str:
    s = max(0, int(sec))
    if s >= 3600:
        h, rem = divmod(s, 3600)
        m = rem // 60
        return f"{h} hr {m:02d} min" if m else f"{h} hr"
    if s >= 60:
        return f"{s // 60} min"
    return f"{s} s"


# ====================================================================== slot widget
class Slot(QWidget):
    clicked = Signal()

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self._key = key
        self._now = _dt.datetime.now()
        self._wifi = {"connected": False, "ssid": "", "signal": 0}
        self._rem = None
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setToolTip("Click to pin this widget")

    def set_now(self, dt):
        self._now = dt
        self.update()

    def set_wifi(self, info):
        if info != self._wifi:
            self._wifi = dict(info or {})
            self.update()

    def set_reminder(self, rem):
        self._rem = rem
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = float(self.width()), float(self.height())
        paint_card(p, QRectF(0.5, 0.5, w - 1, h - 1), 16.0,
                   QColor(255, 255, 255, 30 if self._hover else 16), None, 1.0)
        big = h >= 108.0
        p.setFont(ui_font(8.2, QFont.Weight.DemiBold))
        draw_tracked(p, 14.0, 14.0, WIDGET_LABELS.get(self._key, "WIDGET").upper(),
                     p.font(), DIM_C, 1.0)
        if self._key == "clock":
            self._paint_clock(p, w, h, big)
        elif self._key == "network":
            self._paint_network(p, w, h, big)
        elif self._key == "calendar":
            self._paint_calendar(p, w, h, big)
        else:
            self._paint_countdown(p, w, h, big)
        p.end()

    # ------------------------------------------------------------ clock
    def _paint_clock(self, p, w, h, big):
        now = self._now
        if big:
            p.setFont(ui_font(46, QFont.Weight.DemiBold))
            p.setPen(WHITE)
            p.drawText(QRectF(14, 30, w - 28, 58),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       now.strftime("%H:%M"))
            p.setFont(mono_font(12, QFont.Weight.DemiBold))
            p.setPen(MUTED_C)
            p.drawText(QRectF(w - 90, 46, 76, 22),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                       now.strftime("%S") + " s")
            p.setFont(ui_font(12.6))
            p.setPen(MUTED_C)
            p.drawText(QRectF(14, 94, w - 28, 22),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       now.strftime("%A, %d %B %Y"))
            p.setFont(ui_font(10.2))
            p.setPen(DIM_C)
            iso = now.isocalendar()
            p.drawText(QRectF(14, 118, w - 28, 18),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       f"Day {now.timetuple().tm_yday} · Week {iso.week} · UTC{now.astimezone().strftime('%z')[:3]}")
        else:
            p.setFont(ui_font(24, QFont.Weight.DemiBold))
            p.setPen(WHITE)
            p.drawText(QRectF(14, 20, w - 28, 32),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       now.strftime("%H:%M"))
            p.setFont(ui_font(9.8))
            p.setPen(MUTED_C)
            p.drawText(QRectF(14, 51, w - 28, 18),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       now.strftime("%A, %d %B"))

    # ------------------------------------------------------------ network
    def _paint_network(self, p, w, h, big):
        info = self._wifi or {}
        connected = bool(info.get("connected"))
        ssid = str(info.get("ssid") or "") or ("Not connected" if not connected else "Wi-Fi")
        try:
            sig = int(info.get("signal") or 0)
        except Exception:
            sig = 0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 34 if connected else 20))
        p.drawEllipse(QPointF(w - 28, 26), 15, 15)
        draw_glyph(p, QRectF(w - 43, 11, 30, 30), "wifi", 15,
                   QColor(244, 242, 238, 240 if connected else 105))
        if big:
            p.setFont(ui_font(22, QFont.Weight.DemiBold))
            p.setPen(WHITE if connected else QColor(244, 242, 238, 170))
            p.drawText(QRectF(16, 38, w - 66, 36),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       elide(QFontMetrics(p.font()), ssid, w - 66))
            p.setFont(ui_font(11.5))
            p.setPen(MUTED_C)
            p.drawText(QRectF(16, 78, w - 32, 20),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       f"Connected · signal {sig}%" if connected else "Not connected to Wi-Fi")
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(5):
                bh = 9 + i * 4.5
                on = connected and sig >= int((i + 0.5) * 20)
                p.setBrush(QColor(244, 242, 238, 230) if on else QColor(255, 255, 255, 38))
                p.drawRoundedRect(QRectF(16 + i * 11, 128 - bh, 7, bh), 2.5, 2.5)
        else:
            p.setFont(ui_font(15.5, QFont.Weight.DemiBold))
            p.setPen(WHITE if connected else QColor(244, 242, 238, 170))
            p.drawText(QRectF(14, 24, w - 62, 24),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       elide(QFontMetrics(p.font()), ssid, w - 62))
            p.setFont(ui_font(9.6))
            p.setPen(MUTED_C)
            p.drawText(QRectF(14, 50, w - 28, 18),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       f"Connected · {sig}% signal" if connected else "Not connected")

    # ------------------------------------------------------------ calendar
    def _paint_calendar(self, p, w, h, big):
        now = self._now
        if big:
            p.setFont(ui_font(9.8))
            p.setPen(DIM_C)
            p.drawText(QRectF(w - 78, 9, 64, 16),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), str(now.year))
            p.setFont(ui_font(46, QFont.Weight.DemiBold))
            p.setPen(WHITE)
            p.drawText(QRectF(16, 30, 110, 58),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), str(now.day))
            p.setFont(ui_font(16, QFont.Weight.DemiBold))
            p.setPen(WHITE)
            p.drawText(QRectF(128, 42, w - 148, 24),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), now.strftime("%B"))
            p.setFont(ui_font(12))
            p.setPen(MUTED_C)
            p.drawText(QRectF(128, 68, w - 148, 20),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), now.strftime("%A"))
            p.setFont(ui_font(10.2))
            p.setPen(DIM_C)
            iso = now.isocalendar()
            p.drawText(QRectF(16, 108, w - 32, 18),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       f"Month {now.month} · Week {iso.week} · Day {now.timetuple().tm_yday}")
        else:
            p.setFont(ui_font(9.0))
            p.setPen(DIM_C)
            p.drawText(QRectF(w - 54, 9, 40, 14),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), str(now.year))
            p.setFont(ui_font(26, QFont.Weight.DemiBold))
            p.setPen(WHITE)
            p.drawText(QRectF(14, 20, 40, 36),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), str(now.day))
            p.setFont(ui_font(11.6, QFont.Weight.DemiBold))
            p.setPen(WHITE)
            p.drawText(QRectF(54, 24, w - 64, 18),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), now.strftime("%B"))
            p.setFont(ui_font(9.6))
            p.setPen(MUTED_C)
            p.drawText(QRectF(54, 42, w - 64, 16),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), now.strftime("%A"))

    # ------------------------------------------------------------ countdown
    def _paint_countdown(self, p, w, h, big):
        rem = self._rem
        if not rem:
            if big:
                p.setFont(ui_font(22, QFont.Weight.DemiBold))
                p.setPen(QColor(244, 242, 238, 185))
                p.drawText(QRectF(16, 42, w - 32, 34),
                           int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "No reminders")
                p.setFont(ui_font(11.5))
                p.setPen(MUTED_C)
                p.drawText(QRectF(16, 82, w - 32, 22),
                           int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                           "Add one with the bell button to count down to it here.")
            else:
                p.setFont(ui_font(15.5, QFont.Weight.DemiBold))
                p.setPen(QColor(244, 242, 238, 185))
                p.drawText(QRectF(14, 24, w - 28, 22),
                           int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "No reminders")
                p.setFont(ui_font(9.6))
                p.setPen(DIM_C)
                p.drawText(QRectF(14, 48, w - 28, 18),
                           int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                           "Tap the bell to add one")
            return
        title = str(rem.get("title") or "Reminder")
        try:
            due = float(rem.get("due") or 0.0)
        except Exception:
            due = 0.0
        left = max(0.0, due - self._now.timestamp())
        rtxt = _fmt_remaining(left)
        when = time.strftime("%a %H:%M", time.localtime(due)) if due else ""
        if big:
            p.setFont(ui_font(20, QFont.Weight.DemiBold))
            p.setPen(WHITE)
            p.drawText(QRectF(16, 32, w - 32, 30),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       elide(QFontMetrics(p.font()), title, w - 32))
            p.setFont(mono_font(38, QFont.Weight.DemiBold))
            p.setPen(WHITE)
            p.drawText(QRectF(16, 70, w - 32, 50),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), rtxt)
            p.setFont(ui_font(10.8))
            p.setPen(MUTED_C)
            p.drawText(QRectF(16, 124, w - 32, 18),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       f"Due {when}" + (" · now" if left <= 0 else ""))
        else:
            p.setFont(ui_font(14.2, QFont.Weight.DemiBold))
            p.setPen(WHITE)
            p.drawText(QRectF(14, 20, w - 28, 18),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       elide(QFontMetrics(p.font()), title, w - 28))
            p.setFont(mono_font(18, QFont.Weight.DemiBold))
            p.setPen(WHITE)
            p.drawText(QRectF(14, 38, w - 28, 24),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), rtxt)
            p.setFont(ui_font(8.8))
            p.setPen(DIM_C)
            p.drawText(QRectF(14, 61, w - 28, 14),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       f"Due {when}")


# ====================================================================== reminders
class _RemRow(QWidget):
    deleteClicked = Signal(str)

    def __init__(self, rem: dict, parent=None):
        super().__init__(parent)
        self._rem = dict(rem)
        self._hover = False
        self.setFixedHeight(48)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def _in_del(self, pos) -> bool:
        return pos.x() >= self.width() - 36 and 8 <= pos.y() <= self.height() - 8

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            if self._in_del(e.position()):
                self.deleteClicked.emit(str(self._rem.get("id") or ""))

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = float(self.width()), float(self.height())
        paint_card(p, QRectF(0.5, 0.5, w - 1, h - 1), 13.0,
                   QColor(255, 255, 255, 30 if self._hover else 15),
                   QColor(255, 255, 255, 42 if self._hover else 22), 1.0)
        try:
            due = float(self._rem.get("due") or 0.0)
        except Exception:
            due = 0.0
        now = time.time()
        if due and due > now:
            sub = f"in {_fmt_left_words(due - now)} · {time.strftime('%a %H:%M', time.localtime(due))}"
            sub_col = MUTED_C
        elif due:
            sub = f"due now · {time.strftime('%a %H:%M', time.localtime(due))}"
            sub_col = QColor(AMBER)
        else:
            sub = "no due time"
            sub_col = DIM_C
        p.setFont(ui_font(12.6, QFont.Weight.DemiBold))
        p.setPen(WHITE)
        p.drawText(QRectF(14, 6, w - 58, 19), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), str(self._rem.get("title") or "Reminder"), w - 58))
        p.setFont(ui_font(9.8))
        p.setPen(sub_col)
        p.drawText(QRectF(14, 24, w - 58, 17), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), sub)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 36 if self._hover else 0))
        p.drawEllipse(QPointF(w - 22, h / 2.0), 12, 12)
        draw_glyph(p, QRectF(w - 32, h / 2.0 - 10, 20, 20), "trash", 12,
                   QColor(244, 242, 238, 220 if self._hover else 140))
        p.end()


# ====================================================================== Widgets page
class WidgetsPage(QWidget):
    def __init__(self, ctx, parent=None, W=456, H=196):
        super().__init__(parent)
        self.ctx = ctx
        self.W = int(W)
        self.H = int(H)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setFixedSize(self.W, self.H)

        self._mode = "grid"
        self._tab_key = "clock"
        self._rem_on = False
        self._rem_minutes = 10
        self._now = _dt.datetime.now()

        # header
        self._cap = ElideLabel("WIDGETS", ui_font(8.4, QFont.Weight.DemiBold), DIM_C, self)
        f = self._cap._font
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.1)
        self._cap._font = f
        self._cap.setGeometry(2, 2, 120, 20)

        self._bell = IconButton("bell", 24, 12, self, style="glass", tooltip="Reminders")
        self._bell.move(self.W - 24, 0)
        self._bell.clicked.connect(self._open_reminders)
        self._view_btn = PillButton("Tabs", "ghost", self, height=24, font_size=10.4, pad=20)
        self._view_btn.move(self._bell.x() - 6 - self._view_btn.width(), 0)
        self._view_btn.clicked.connect(self._toggle_mode)

        self._slots = {k: Slot(k, self) for k in WIDGET_KEYS}
        for k, s in self._slots.items():
            s.clicked.connect(lambda key=k: self._pin(key))
            s.hide()

        self._tab_pills = {}
        for k in WIDGET_KEYS:
            b = PillButton(WIDGET_LABELS[k], "ghost", self, height=24, font_size=10.4, pad=18)
            b.clicked.connect(lambda key=k: self._select_tab(key))
            b.hide()
            self._tab_pills[k] = b

        self._unpin_btn = PillButton("Unpin", "ghost", self, height=26, font_size=10.6, icon="pin")
        self._unpin_btn.clicked.connect(self._unpin)
        self._unpin_btn.hide()

        # ---- reminders subpage
        self._rem = QWidget(self)
        self._rem.setGeometry(0, 0, self.W, self.H)
        self._rem.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._rem.hide()
        self._rem_back = PillButton("Back", "ghost", self._rem, height=26, font_size=10.6, icon="back")
        self._rem_back.move(0, 0)
        self._rem_back.clicked.connect(self._rem_back_clicked)
        self._rem_title = ElideLabel("Reminders", ui_font(13.5, QFont.Weight.DemiBold), WHITE, self._rem)
        self._rem_title.setGeometry(self._rem_back.width() + 8, 0, 150, 26)
        self._rem_new = PillButton("New reminder", "primary", self._rem, height=26, font_size=10.6, icon="plus")
        self._rem_new.move(self.W - self._rem_new.width(), 0)
        self._rem_new.clicked.connect(self._rem_show_comp)

        self._rem_empty = EmptyHint("clock", "No reminders yet",
                                    "Add a reminder and the notch will alert you.", self._rem)
        self._rem_empty.setGeometry(0, 44, self.W, 120)
        self._rem_sa, self._rem_inner, self._rem_lay = scroll_area(
            self._rem, 0, 36, self.W - 6, self.H - 40, spacing=6, margins=(0, 0, 4, 0))

        self._rem_comp = QWidget(self._rem)
        self._rem_comp.setGeometry(0, 36, self.W, self.H - 40)
        self._rem_comp.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._rem_comp.hide()
        cl = ElideLabel("What should I remind you about?", ui_font(11.5, QFont.Weight.DemiBold), MUTED_C, self._rem_comp)
        cl.setGeometry(0, 0, 300, 20)
        self._rem_edit = QLineEdit(self._rem_comp)
        self._rem_edit.setPlaceholderText("Reminder title…")
        self._rem_edit.setFont(ui_font(12.5))
        self._rem_edit.setGeometry(0, 24, self.W, 34)
        self._rem_edit.returnPressed.connect(self._save_rem)
        self._rem_presets = {}
        px = 0
        for mins, text in ((10, "10 min"), (30, "30 min"), (60, "1 hour"), (120, "2 hours")):
            b = PillButton(text, "ghost", self._rem_comp, height=26, font_size=10.5, pad=18)
            b.move(px, 68)
            b.clicked.connect(lambda m=mins: self._set_preset(m))
            px += b.width() + 6
            self._rem_presets[mins] = b
        self._rem_cancel = PillButton("Cancel", "ghost", self._rem_comp, height=30, font_size=11.2)
        self._rem_cancel.move(0, 110)
        self._rem_cancel.clicked.connect(self._rem_show_list)
        self._rem_save = PillButton("Save reminder", "primary", self._rem_comp, height=30, font_size=11.2)
        self._rem_save.move(self.W - self._rem_save.width(), 110)
        self._rem_save.clicked.connect(self._save_rem)

        self._refresh_presets()
        self._load_pinned()
        self._apply_view()
        self._tick()

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

        wifi = getattr(ctx, "wifi", None)
        if wifi is not None and hasattr(wifi, "changed"):
            wifi.changed.connect(lambda _info: self._tick())

    # ------------------------------------------------------------ helpers
    def on_show(self):
        self._tick()
        if not self._timer.isActive():
            self._timer.start()
        if self._rem_on:
            self._rem_show_list()

    def on_hide(self):
        pass

    def _pinned_key(self) -> str:
        raw = self.ctx.settings.get("pinned_widgets")
        if isinstance(raw, list) and raw and raw[0] in WIDGET_KEYS:
            return str(raw[0])
        return ""

    def _load_pinned(self):
        k = self._pinned_key()
        self._tab_key = k or "clock"

    def _toggle_mode(self):
        self._mode = "tabs" if self._mode == "grid" else "grid"
        self._view_btn.set_text("Grid" if self._mode == "tabs" else "Tabs")
        self._view_btn.move(self._bell.x() - 6 - self._view_btn.width(), 0)
        self._apply_view()

    def _select_tab(self, key: str):
        self._tab_key = key
        self._apply_view()

    def _pin(self, key: str):
        self.ctx.settings["pinned_widgets"] = [key]
        self._tab_key = key
        self._save()
        self._apply_view()

    def _unpin(self):
        self.ctx.settings["pinned_widgets"] = []
        self._save()
        self._apply_view()

    def _save(self):
        try:
            self.ctx.save_settings()
        except Exception:
            pass

    def _apply_view(self):
        if self._rem_on:
            return
        pinned = self._pinned_key()
        for s in self._slots.values():
            s.hide()
        self._unpin_btn.hide()
        for b in self._tab_pills.values():
            b.hide()
        if pinned:
            s = self._slots[pinned]
            s.setGeometry(0, 30, self.W, self.H - 32)
            s.show()
            self._unpin_btn.move(self.W - self._unpin_btn.width() - 14, 42)
            self._unpin_btn.show()
            self._unpin_btn.raise_()
            self._view_btn.hide()
            return
        self._view_btn.move(self._bell.x() - 6 - self._view_btn.width(), 0)
        self._view_btn.show()
        if self._mode == "tabs":
            x = 0
            for k in WIDGET_KEYS:
                b = self._tab_pills[k]
                b.set_kind("primary" if k == self._tab_key else "ghost")
                b.move(x, 30)
                b.show()
                x += b.width() + 6
            s = self._slots[self._tab_key]
            s.setGeometry(0, 60, self.W, self.H - 62)
            s.show()
        else:
            for i, k in enumerate(WIDGET_KEYS):
                s = self._slots[k]
                s.setGeometry((i % 2) * 232, 30 + (i // 2) * 83, 224, 79)
                s.show()

    # ------------------------------------------------------------ ticking
    def _tick(self):
        now = _dt.datetime.now()
        self._now = now
        ts = now.timestamp()
        raw = self.ctx.settings.get("reminders")
        rems = raw if isinstance(raw, list) else []
        nearest = None
        fired = []
        for r in rems:
            if not isinstance(r, dict):
                continue
            try:
                due = float(r.get("due") or 0.0)
            except Exception:
                continue
            if not due:
                continue
            if not r.get("notified") and due <= ts:
                r["notified"] = True
                fired.append(r)
            if due > ts:
                if nearest is None or due < float(nearest.get("due") or 0.0):
                    nearest = r
        if fired:
            self._save()
            for r in fired:
                try:
                    self.ctx.notch._toast_cb(f"Reminder: {r.get('title', '')}", "info")
                except Exception:
                    pass
            if self._rem_on:
                self._rem_show_list()
        wifi = getattr(self.ctx, "wifi", None)
        info = getattr(wifi, "info", {}) if wifi is not None else {}
        for s in self._slots.values():
            s.set_now(now)
            s.set_wifi(info)
            s.set_reminder(nearest)

    # ------------------------------------------------------------ reminders UI
    def _open_reminders(self):
        self._rem_on = True
        for s in self._slots.values():
            s.hide()
        for b in self._tab_pills.values():
            b.hide()
        self._unpin_btn.hide()
        self._cap.hide()
        self._bell.hide()
        self._view_btn.hide()
        self._rem.show()
        self._rem_show_list()

    def _close_reminders(self):
        self._rem_on = False
        self._rem.hide()
        self._cap.show()
        self._bell.show()
        self._apply_view()

    def _rem_back_clicked(self):
        if self._rem_comp.isVisible():
            self._rem_show_list()
        else:
            self._close_reminders()

    def _rem_show_list(self):
        self._rem_comp.hide()
        self._rem_title.setText("Reminders")
        self._rem_new.show()
        self._reload_rem_list()
        self._rem_back.set_text("Back")

    def _reload_rem_list(self):
        clear_layout(self._rem_lay)
        raw = self.ctx.settings.get("reminders")
        rems = [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []
        rems = sorted(rems, key=lambda r: float(r.get("due") or 0.0))
        if not rems:
            self._rem_sa.hide()
            self._rem_empty.show()
        else:
            self._rem_empty.hide()
            self._rem_sa.show()
            for r in rems:
                row = _RemRow(r, self._rem_inner)
                row.deleteClicked.connect(self._delete_rem)
                self._rem_lay.addWidget(row)
            self._rem_lay.addStretch(1)

    def _delete_rem(self, rid: str):
        raw = self.ctx.settings.get("reminders")
        if isinstance(raw, list):
            self.ctx.settings["reminders"] = [r for r in raw if not (isinstance(r, dict) and str(r.get("id") or "") == rid)]
            self._save()
        self._reload_rem_list()
        self._tick()

    def _rem_show_comp(self):
        self._rem_title.setText("New reminder")
        self._rem_new.hide()
        self._rem_sa.hide()
        self._rem_empty.hide()
        self._rem_comp.show()
        self._rem_back.set_text("Back")
        self._rem_edit.clear()
        self._set_preset(10)
        self._rem_edit.setFocus()

    def _set_preset(self, mins: int):
        self._rem_minutes = int(mins)
        self._refresh_presets()

    def _refresh_presets(self):
        for mins, b in self._rem_presets.items():
            b.set_kind("primary" if mins == self._rem_minutes else "ghost")

    def _save_rem(self):
        text = self._rem_edit.text().strip()
        if not text:
            self._toast("Enter a reminder title", "warn")
            return
        due = time.time() + self._rem_minutes * 60
        raw = self.ctx.settings.get("reminders")
        rems = list(raw) if isinstance(raw, list) else []
        rems.append({"id": f"rem-{int(time.time() * 1000)}", "title": text[:90],
                     "due": due, "notified": False})
        self.ctx.settings["reminders"] = rems
        self._save()
        self._toast(f"Reminder set for {time.strftime('%H:%M', time.localtime(due))}", "success")
        self._rem_show_list()
        self._tick()

    def _toast(self, text: str, kind: str = "info"):
        try:
            self.ctx.notch._toast_cb(text, kind)
        except Exception:
            pass
