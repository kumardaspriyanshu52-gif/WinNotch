"""Shared building blocks for WinNotch's OpenPixel-style panes."""
from __future__ import annotations

import datetime as _dt
import math

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFrame, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget,
)

from theme import (
    AMBER, CARD_FILL, DIM, GREEN, INK, MUTED, RED, TEXT, glyph, icon_font, liquid_border_pen,
    LIQUID_ELEMENT_BORDER_STOPS, liquid_gradient, mix_hex, mono_font, qcolor, ui_font,
)
from widgets import (
    draw_brand_icon, draw_glyph, draw_tracked, elide, paint_card, prep_painter,
)


# ---------------------------------------------------------------------- misc helpers
def toast(ctx, text: str, kind: str = "info"):
    try:
        n = getattr(ctx, "notch", None)
        if n is not None:
            n._toast_cb(text, kind)
            return
        ctx.toast.show_message(text, QPoint(960, 80), kind)
    except Exception:
        pass


def lbl(parent, text: str = "", size: float = 12, weight=QFont.Weight.Normal, color=None,
        align=None, wrap: bool = False, mono: bool = False) -> QLabel:
    l = QLabel(str(text), parent)
    l.setFont(mono_font(size, weight) if mono else ui_font(size, weight))
    l.setStyleSheet(f"color: {color or TEXT}; background: transparent;")
    if align is not None:
        l.setAlignment(align)
    l.setWordWrap(wrap)
    l.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    return l


def tracked_lbl(parent, text: str, size: float = 8.5, color=None) -> QLabel:
    """Small uppercase-ish caption label with letter spacing."""
    l = lbl(parent, text, size, QFont.Weight.DemiBold, color or DIM)
    f = l.font()
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.1)
    l.setFont(f)
    return l


def scroll_area(parent, x: int, y: int, w: int, h: int, spacing: int = 6, margins=(0, 0, 4, 0)):
    sa = QScrollArea(parent)
    sa.setGeometry(x, y, w, h)
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sa.setStyleSheet("QScrollArea{background:transparent;border:none;} "
                     "QScrollArea>QWidget>QWidget{background:transparent;}")
    sa.viewport().setStyleSheet("background: transparent;")
    inner = QWidget()
    inner.setStyleSheet("background: transparent;")
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    sa.setWidget(inner)
    return sa, inner, lay


def clear_layout(lay):
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def fmt_tokens(n) -> str:
    try:
        n = float(n or 0)
    except Exception:
        n = 0.0
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M".replace(".00M", "M")
    if n >= 10_000:
        return f"{n / 1000:.1f}K".replace(".0K", "K")
    if n >= 1000:
        return f"{n / 1000:.2f}K".replace(".00K", "K")
    return f"{int(n)}"


def fmt_cost(c) -> str:
    try:
        c = float(c or 0)
    except Exception:
        c = 0.0
    if 0 < c < 0.01:
        return "<$0.01"
    return f"${c:.2f}"


def _rounded(r: QRectF, rad: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(r, rad, rad)
    return path


def draw_wrapped(p: QPainter, rect: QRectF, text: str, font: QFont, color, max_lines: int = 3):
    """Simple clipped word-wrapped text draw."""
    if not text:
        return
    p.save()
    p.setClipRect(rect)
    p.setFont(font)
    p.setPen(QColor(color) if not isinstance(color, QColor) else color)
    fm = QFontMetrics(font)
    line_h = fm.lineSpacing()
    lines = []
    for para in str(text).splitlines() or [""]:
        words = para.split()
        if not words:
            lines.append("")
            continue
        cur = words[0]
        for w in words[1:]:
            test = cur + " " + w
            if fm.horizontalAdvance(test) <= rect.width():
                cur = test
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = fm.elidedText(lines[-1] + " …", Qt.TextElideMode.ElideRight, int(rect.width()))
    y = rect.top()
    for line in lines:
        p.drawText(QRectF(rect.left(), y, rect.width(), line_h),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), line)
        y += line_h
    p.restore()


# ---------------------------------------------------------------------- Pane base
class Pane(QWidget):
    def __init__(self, ctx, parent=None, w: int = 456, h: int = 200):
        super().__init__(parent)
        self.ctx = ctx
        self.W = int(w)
        self.H = int(h)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setFixedSize(self.W, self.H)

    def on_show(self):
        pass

    def on_hide(self):
        pass

    def toast(self, text: str, kind: str = "info"):
        toast(self.ctx, text, kind)


# ---------------------------------------------------------------------- Ring
class Ring(QWidget):
    clicked = Signal()

    def __init__(self, parent=None, size: int = 100, thickness: float = 9.0, color=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._value = 0.0
        self._thick = float(thickness)
        self._color = QColor(color) if color is not None else QColor(244, 242, 238)
        self._center = ""
        self._sub = ""
        self._glyph = None
        self._glyph_size = 22.0
        self._glyph_color = QColor(244, 242, 238)
        self._hover = False
        self._clickable = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_clickable(self, on: bool):
        self._clickable = bool(on)
        if on:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_value(self, v: float):
        v = max(0.0, min(1.0, float(v)))
        if abs(v - self._value) > 0.002:
            self._value = v
            self.update()

    def set_color(self, color):
        c = QColor(color) if not isinstance(color, QColor) else QColor(color)
        if c != self._color:
            self._color = c
            self.update()

    def set_glyph_color(self, color):
        c = QColor(color) if not isinstance(color, QColor) else QColor(color)
        if c != self._glyph_color:
            self._glyph_color = c
            self.update()

    def set_center(self, text: str = "", sub: str = "", glyph_key=None, glyph_size: float = 22.0):
        self._center = text
        self._sub = sub
        self._glyph = glyph_key
        self._glyph_size = glyph_size
        self.update()

    def enterEvent(self, e):
        if self._clickable:
            self._hover = True
            self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if self._clickable and e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, e):
        p = prep_painter(self)
        w = float(self.width())
        h = float(self.height())
        t = self._thick
        r = QRectF(t * 0.5 + 1.0, t * 0.5 + 1.0, w - t - 2.0, h - t - 2.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 34), t, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(r, 0, 360 * 16)
        if self._value > 0.004:
            col = QColor(self._color)
            if self._hover and self._clickable:
                col = QColor(255, 255, 255)
            p.setPen(QPen(col, t, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(r, 90 * 16, int(-360 * 16 * self._value))
        cx, cy = w * 0.5, h * 0.5
        if self._glyph:
            draw_glyph(p, QRectF(cx - 18, cy - 18, 36, 36), self._glyph, self._glyph_size, self._glyph_color)
        elif self._center:
            has_sub = bool(self._sub)
            if has_sub:
                p.setFont(ui_font(max(10, w * 0.17), QFont.Weight.DemiBold))
                p.setPen(QColor(244, 242, 238))
                p.drawText(QRectF(0, 0, w, h * 0.62), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom), self._center)
                p.setFont(ui_font(9.5))
                p.setPen(QColor(206, 203, 196))
                p.drawText(QRectF(0, h * 0.64, w, h * 0.22), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), self._sub)
            else:
                p.setFont(ui_font(max(11, w * 0.2), QFont.Weight.DemiBold))
                p.setPen(QColor(244, 242, 238))
                p.drawText(QRectF(0, 0, w, h), int(Qt.AlignmentFlag.AlignCenter), self._center)
        p.end()


# ---------------------------------------------------------------------- Vertical fill slider (Controls)
class VSlider(QWidget):
    valueChanged = Signal(float)
    pressed = Signal()
    released = Signal(float)

    def __init__(self, icon_key: str, parent=None, value: float = 50.0):
        super().__init__(parent)
        self._icon = icon_key
        self._value = max(0.0, min(100.0, float(value)))
        self._drag = False
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._tip = ""
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def value(self) -> float:
        return self._value

    def set_value(self, v: float):
        v = max(0.0, min(100.0, float(v)))
        if abs(v - self._value) > 0.05:
            self._value = v
            self.update()

    def _value_from_y(self, y: float) -> float:
        top = 5.0
        bottom = self.height() - 5.0
        frac = 1.0 - (y - top) / max(1.0, bottom - top)
        return max(0.0, min(100.0, frac * 100.0))

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = True
            self.pressed.emit()
            v = self._value_from_y(e.position().y())
            if abs(v - self._value) > 0.01:
                self._value = v
                self.update()
                self.valueChanged.emit(v)
            self.grabMouse()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag:
            v = self._value_from_y(e.position().y())
            if abs(v - self._value) > 0.01:
                self._value = v
                self.update()
                self.valueChanged.emit(v)
            e.accept()

    def mouseReleaseEvent(self, e):
        if self._drag and e.button() == Qt.MouseButton.LeftButton:
            self._drag = False
            self.releaseMouse()
            self.released.emit(self._value)
            e.accept()

    def wheelEvent(self, e):
        d = 5.0 if e.angleDelta().y() > 0 else -5.0
        v = max(0.0, min(100.0, self._value + d))
        if abs(v - self._value) > 0.01:
            self._value = v
            self.update()
            self.valueChanged.emit(v)
        e.accept()

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        rad = 16.0
        path = _rounded(r, rad)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 36 if self._hover or self._drag else 24))
        p.drawPath(path)
        frac = max(0.0, min(1.0, self._value / 100.0))
        fill_h = max(18.0, r.height() * frac)
        fill = QRectF(r.left(), r.bottom() - fill_h, r.width(), fill_h)
        p.save()
        p.setClipPath(path)
        grad = QLinearGradient(0, fill.top(), 0, fill.bottom())
        grad.setColorAt(0.0, QColor(248, 246, 242, 250))
        grad.setColorAt(1.0, QColor(228, 225, 219, 240))
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(fill.adjusted(2, 0, -2, 0), rad - 2, rad - 2)
        p.restore()
        # icon near the bottom
        icon_col = QColor(INK) if fill_h > 42 else QColor(244, 242, 238, 230)
        draw_glyph(p, QRectF(0, r.bottom() - 34, r.width(), 26), self._icon, 18, icon_col)
        # percentage near the top
        v = int(round(self._value))
        top_col = QColor(INK) if fill_h > r.height() - 30 else QColor(244, 242, 238, 235)
        p.setFont(mono_font(10.5, QFont.Weight.DemiBold))
        p.setPen(top_col)
        p.drawText(QRectF(0, r.top() + 10, r.width(), 16), int(Qt.AlignmentFlag.AlignCenter), f"{v}%")
        p.end()


# ---------------------------------------------------------------------- Toggle tile (Controls)
class ToggleTile(QWidget):
    toggled = Signal(bool)

    def __init__(self, icon_key: str, label: str, checked: bool = True, parent=None):
        super().__init__(parent)
        self._icon = icon_key
        self._label = label
        self._checked = bool(checked)
        self._hover = False
        self._pressed = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, on: bool, emit: bool = False):
        on = bool(on)
        if on != self._checked:
            self._checked = on
            self.update()
            if emit:
                self.toggled.emit(on)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._pressed:
            self._pressed = False
            if self.rect().contains(e.position().toPoint()):
                self._checked = not self._checked
                self.update()
                self.toggled.emit(self._checked)
            else:
                self.update()

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        fill = QColor(255, 255, 255, 34 if self._hover else 22)
        if self._pressed:
            fill = QColor(255, 255, 255, 48)
        paint_card(p, r, 14, fill)
        icon_col = QColor(244, 242, 238, 235 if self._checked else 130)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 30 if self._checked else 14))
        p.drawEllipse(QPointF(21, r.center().y()), 13, 13)
        draw_glyph(p, QRectF(8, r.center().y() - 13, 26, 26), self._icon, 14, icon_col)
        p.setFont(ui_font(11.5, QFont.Weight.DemiBold if self._checked else QFont.Weight.Medium))
        p.setPen(QColor(244, 242, 238, 245 if self._checked else 150))
        p.drawText(QRectF(40, 0, r.width() - 84, r.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elide(QFontMetrics(p.font()), self._label, r.width() - 84))
        # switch
        sw, sh = 30.0, 18.0
        sr = QRectF(r.right() - sw - 10, r.center().y() - sh / 2.0, sw, sh)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(244, 242, 238, 218) if self._checked else QColor(255, 255, 255, 48))
        p.drawRoundedRect(sr, sh / 2.0, sh / 2.0)
        kd = sh - 4.0
        kx = sr.right() - kd - 2.0 if self._checked else sr.left() + 2.0
        p.setBrush(QColor(12, 12, 14) if self._checked else QColor(244, 242, 238, 220))
        p.drawEllipse(QRectF(kx, sr.top() + 2.0, kd, kd))
        p.end()


# ---------------------------------------------------------------------- Stat card (GitHub / AI usage)
class StatCard(QWidget):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self._title = title
        self._value = "—"
        self._sub = ""
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_stat(self, value: str, sub: str = ""):
        if value == self._value and sub == self._sub:
            return
        self._value = str(value)
        self._sub = str(sub)
        self.update()

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        paint_card(p, r, 14, QColor(255, 255, 255, 20))
        draw_tracked(p, 12.0, 15.0, self._title, ui_font(8.2, QFont.Weight.DemiBold), QColor(206, 203, 196), 1.0)
        p.setFont(ui_font(19, QFont.Weight.DemiBold))
        p.setPen(QColor(244, 242, 238))
        p.drawText(QRectF(12, 22, r.width() - 24, 26), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), self._value, r.width() - 24))
        if self._sub:
            p.setFont(ui_font(10))
            p.setPen(QColor(206, 203, 196))
            p.drawText(QRectF(12, r.height() - 24, r.width() - 24, 18), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       elide(QFontMetrics(p.font()), self._sub, r.width() - 24))
        p.end()


# ---------------------------------------------------------------------- GitHub heatmap
HEAT_COLOURS = ["#1B1D22", "#0E4429", "#166A38", "#26A641", "#39D353"]


class Heatmap(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._by_date = {}
        self._year = _dt.date.today().year
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_data(self, contribs, year: int):
        self._year = int(year)
        self._by_date = {}
        for c in contribs or []:
            try:
                self._by_date[str(c.get("date"))[:10]] = int(c.get("level") or 0)
            except Exception:
                continue
        self.update()

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = float(self.width()), float(self.height())
        gap = 2.0
        cell = min(11.0, (w - 52 * gap) / 53.0, (h - 6 * gap) / 7.0)
        if cell < 2.0:
            p.end()
            return
        grid_w = 53 * cell + 52 * gap
        x0 = (w - grid_w) * 0.5
        jan1 = _dt.date(self._year, 1, 1)
        start = jan1 - _dt.timedelta(days=(jan1.weekday() + 1) % 7)  # Sunday on/before Jan 1
        levels = sorted(set(range(5)))
        p.setPen(Qt.PenStyle.NoPen)
        for col in range(53):
            for row in range(7):
                d = start + _dt.timedelta(days=col * 7 + row)
                if d.year != self._year:
                    continue
                lvl = self._by_date.get(d.isoformat(), 0)
                lvl = max(0, min(4, lvl))
                p.setBrush(QColor(HEAT_COLOURS[lvl]))
                rr = QRectF(x0 + col * (cell + gap), row * (cell + gap) + (h - (7 * cell + 6 * gap)) * 0.5, cell, cell)
                p.drawRoundedRect(rr, 2.0, 2.0)
        p.end()


class HeatLegend(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(96, 16)

    def paintEvent(self, e):
        p = prep_painter(self)
        p.setFont(ui_font(9))
        p.setPen(QColor(162, 160, 154))
        p.drawText(QRectF(0, 0, 28, 16), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "Less")
        p.setPen(Qt.PenStyle.NoPen)
        for i, col in enumerate(HEAT_COLOURS):
            p.setBrush(QColor(col))
            p.drawRoundedRect(QRectF(30 + i * 10, 3, 8, 8), 2, 2)
        p.setPen(QColor(162, 160, 154))
        p.drawText(QRectF(82, 0, 20, 16), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), "More")
        p.end()


# ---------------------------------------------------------------------- Brand mark
class BrandMark(QWidget):
    def __init__(self, kind: str, size: int = 32, parent=None):
        super().__init__(parent)
        self._kind = kind
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, e):
        p = prep_painter(self)
        draw_brand_icon(p, self.width() * 0.5, self.height() * 0.5, self.width() * 0.86, self._kind)
        p.end()


# ---------------------------------------------------------------------- Form dialog
class FormDialog(QDialog):
    """Small neutral multi-field dialog."""

    def __init__(self, parent, title: str, fields, ok_text: str = "Save"):
        """fields: list of (label, placeholder, default, password_bool)."""
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setFixedWidth(360)
        from PySide6.QtWidgets import QVBoxLayout, QLabel
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(8)
        tl = QLabel(title, self)
        tl.setFont(ui_font(14, QFont.Weight.DemiBold))
        tl.setStyleSheet("color: #F4F2EE; background: transparent;")
        lay.addWidget(tl)
        self._edits = []
        for (flabel, ph, default, password) in fields:
            cap = QLabel(flabel, self)
            cap.setFont(ui_font(10, QFont.Weight.DemiBold))
            cap.setStyleSheet("color: #CECBC4; background: transparent;")
            lay.addWidget(cap)
            ed = QLineEdit(self)
            ed.setFont(ui_font(12.5))
            ed.setPlaceholderText(ph or "")
            ed.setText(default or "")
            if password:
                ed.setEchoMode(QLineEdit.EchoMode.Password)
            lay.addWidget(ed)
            self._edits.append(ed)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=self)
        box.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
        box.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancel")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def values(self) -> list[str]:
        return [e.text() for e in self._edits]
