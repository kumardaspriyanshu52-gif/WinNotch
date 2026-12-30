"""Reusable custom-painted widgets for WinNotch (OpenPixel Liquid Glass style)."""
from __future__ import annotations

import math
import random

from PySide6.QtCore import (
    Property, QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation, QRect, QRectF,
    QSize, Qt, QTimer, Signal,
)
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient,
)
from PySide6.QtWidgets import QHBoxLayout, QWidget

from theme import (
    ACCENT_A, ACCENT_B, ACCENT_C, ACCENT_D, AMBER, BLUE, CARD_FILL, DIM, GLASS_EDGE,
    GLASS_HOVER, GLASS_PRESSED, GREEN, INK, LIQUID_ELEMENT_BORDER_STOPS, MUTED, RED, TEXT,
    glyph, icon_font, liquid_border_pen, liquid_gradient, qcolor, ui_font,
)

WHITE = QColor(255, 255, 255)


# ====================================================================== painting helpers
def prep_painter(widget) -> QPainter:
    p = QPainter(widget)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    return p


def accent_gradient(x0: float, x1: float) -> QLinearGradient:
    """Neutral white Liquid Glass accent gradient."""
    g = QLinearGradient(x0, 0, x1, 0)
    g.setColorAt(0.0, QColor(ACCENT_A))
    g.setColorAt(0.5, QColor(ACCENT_B))
    g.setColorAt(1.0, QColor(ACCENT_C))
    return g


def paint_card(p: QPainter, rect: QRectF, radius: float = 16, fill=None, border=None, border_w: float = 1.0):
    fill = fill if fill is not None else QColor(255, 255, 255, 18)
    if border is None:
        pen = QPen(QBrush(liquid_gradient(LIQUID_ELEMENT_BORDER_STOPS)), border_w)
    else:
        pen = QPen(border, border_w)
    p.setPen(pen)
    p.setBrush(fill)
    p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)


def draw_glyph(p: QPainter, rect: QRectF, key: str, size: float, color):
    p.setFont(icon_font(size))
    p.setPen(QPen(QColor(color) if not isinstance(color, QColor) else color))
    p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), glyph(key, size, "#fff"))


def draw_glyph_in_rect(p: QPainter, rect: QRectF, key: str, size: float, color):
    draw_glyph(p, rect, key, size, color)


def rounded_pixmap(pm: QPixmap, w: int, h: int, radius: float) -> QPixmap:
    """Scale/crop a pixmap to fill w x h and return it with rounded corners."""
    if pm is None or pm.isNull() or w <= 0 or h <= 0:
        return QPixmap()
    scaled = pm.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    x = max(0, (scaled.width() - w) // 2)
    y = max(0, (scaled.height() - h) // 2)
    scaled = scaled.copy(x, y, w, h)
    out = QPixmap(w, h)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, scaled)
    p.end()
    return out


def elide(fm: QFontMetrics, text: str, width: float) -> str:
    return fm.elidedText(text or "", Qt.TextElideMode.ElideRight, int(max(10, width)))


def draw_tracked(p: QPainter, x: float, cy: float, text: str, font: QFont, color, tracking: float = 1.0) -> float:
    """Draw letter-spaced text (vertically centred on cy). Returns the end x."""
    p.setFont(font)
    p.setPen(QPen(QColor(color) if not isinstance(color, QColor) else color))
    fm = QFontMetrics(font)
    base = cy + (fm.ascent() - fm.descent()) / 2.0
    cx = x
    for ch in text:
        p.drawText(QPointF(cx, base), ch)
        cx += fm.horizontalAdvance(ch) + tracking
    return cx - (tracking if text else 0)


def draw_text(p: QPainter, rect: QRectF, text: str, font: QFont, color, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter):
    p.setFont(font)
    p.setPen(QColor(color) if not isinstance(color, QColor) else color)
    p.drawText(rect, int(align), text or "")


# ====================================================================== brand icons (vector)
def draw_brand_icon(p: QPainter, cx: float, cy: float, size: float, kind: str, color=None, muted: bool = False):
    """Small vector marks for brands Segoe Fluent Icons doesn't ship."""
    s = float(size)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if color is None:
        col = QColor("#F4F2EE")
    else:
        col = QColor(color) if not isinstance(color, QColor) else QColor(color)
    kind = (kind or "custom").lower()

    def pen(w=None, c=None):
        pn = QPen(c if c is not None else col, w if w is not None else max(1.3, s * 0.075))
        pn.setCapStyle(Qt.PenCapStyle.RoundCap)
        pn.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pn)
        p.setBrush(Qt.BrushStyle.NoBrush)
        return pn

    if kind in ("youtube", "ytmusic"):
        red = col if muted else QColor("#FF3B30" if kind == "ytmusic" else "#FF0033")
        if kind == "ytmusic":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(red)
            p.drawEllipse(QPointF(cx, cy), s * 0.46, s * 0.46)
            pen(s * 0.085, QColor(255, 255, 255, 235 if not muted else col.alpha()))
            p.drawEllipse(QPointF(cx, cy), s * 0.27, s * 0.27)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 235))
            tri = QPainterPath()
            tri.moveTo(cx - s * 0.07, cy - s * 0.12)
            tri.lineTo(cx + s * 0.14, cy)
            tri.lineTo(cx - s * 0.07, cy + s * 0.12)
            tri.closeSubpath()
            p.drawPath(tri)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(red)
            p.drawRoundedRect(QRectF(cx - s * 0.50, cy - s * 0.35, s, s * 0.70), s * 0.18, s * 0.18)
            p.setBrush(QColor(255, 255, 255, 240))
            tri = QPainterPath()
            tri.moveTo(cx - s * 0.14, cy - s * 0.18)
            tri.lineTo(cx + s * 0.21, cy)
            tri.lineTo(cx - s * 0.14, cy + s * 0.18)
            tri.closeSubpath()
            p.drawPath(tri)
    elif kind == "spotify":
        green = col if muted else QColor("#1ED760")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(green)
        p.drawEllipse(QPointF(cx, cy), s * 0.46, s * 0.46)
        pen(s * 0.085, QColor(10, 12, 14, 230))
        for dy, w, span in ((-0.15, 0.36, 0.28), (0.0, 0.44, 0.33), (0.15, 0.40, 0.27)):
            path = QPainterPath()
            path.moveTo(cx - span * s, cy + dy * s + s * 0.05)
            path.quadTo(cx, cy + dy * s - s * 0.10, cx + span * s, cy + dy * s - s * 0.02)
            p.drawPath(path)
    elif kind == "discord":
        c = col if muted else QColor("#5865F2")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        # rounded controller-ish face
        path = QPainterPath()
        path.moveTo(cx - s * 0.42, cy - s * 0.20)
        path.quadTo(cx - s * 0.34, cy - s * 0.42, cx - s * 0.10, cy - s * 0.36)
        path.quadTo(cx, cy - s * 0.30, cx + s * 0.10, cy - s * 0.36)
        path.quadTo(cx + s * 0.34, cy - s * 0.42, cx + s * 0.42, cy - s * 0.20)
        path.quadTo(cx + s * 0.48, cy + s * 0.10, cx + s * 0.30, cy + s * 0.34)
        path.quadTo(cx + s * 0.10, cy + s * 0.26, cx + s * 0.06, cy + s * 0.22)
        path.quadTo(cx, cy + s * 0.28, cx - s * 0.06, cy + s * 0.22)
        path.quadTo(cx - s * 0.10, cy + s * 0.26, cx - s * 0.30, cy + s * 0.34)
        path.quadTo(cx - s * 0.48, cy + s * 0.10, cx - s * 0.42, cy - s * 0.20)
        path.closeSubpath()
        p.drawPath(path)
        p.setBrush(QColor(255, 255, 255, 235))
        p.drawEllipse(QPointF(cx - s * 0.16, cy - s * 0.02), s * 0.085, s * 0.105)
        p.drawEllipse(QPointF(cx + s * 0.16, cy - s * 0.02), s * 0.085, s * 0.105)
    elif kind == "github":
        c = col if muted else col
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        path = QPainterPath()
        path.addEllipse(QPointF(cx, cy + s * 0.04), s * 0.43, s * 0.41)
        path.addEllipse(QPointF(cx - s * 0.28, cy - s * 0.31), s * 0.16, s * 0.18)
        path.addEllipse(QPointF(cx + s * 0.28, cy - s * 0.31), s * 0.16, s * 0.18)
        p.drawPath(path)
        # face cutout
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        p.setBrush(QColor(0, 0, 0, 0))
        p.drawEllipse(QPointF(cx - s * 0.16, cy - s * 0.04), s * 0.065, s * 0.075)
        p.drawEllipse(QPointF(cx + s * 0.16, cy - s * 0.04), s * 0.065, s * 0.075)
        path = QPainterPath()
        path.addEllipse(QPointF(cx, cy + s * 0.16), s * 0.10, s * 0.09)
        p.drawPath(path)
        p.setBrush(c)
        path = QPainterPath()
        path.moveTo(cx - s * 0.18, cy + s * 0.38)
        path.quadTo(cx - s * 0.05, cy + s * 0.34, cx - s * 0.06, cy + s * 0.20)
        path.lineTo(cx + s * 0.06, cy + s * 0.20)
        path.quadTo(cx + s * 0.05, cy + s * 0.34, cx + s * 0.22, cy + s * 0.38)
        path.lineTo(cx + s * 0.18, cy + s * 0.54)
        path.quadTo(cx + s * 0.04, cy + s * 0.46, cx, cy + s * 0.30)
        path.quadTo(cx - s * 0.04, cy + s * 0.46, cx - s * 0.22, cy + s * 0.52)
        path.closeSubpath()
        p.drawPath(path)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    elif kind == "claude":
        c = col if muted else QColor("#D97757")
        pen(s * 0.11, c)
        for i in range(8):
            ang = i * math.pi / 4 + 0.25
            r0, r1 = s * 0.10, s * (0.44 if i % 2 == 0 else 0.36)
            p.drawLine(QPointF(cx + math.cos(ang) * r0, cy + math.sin(ang) * r0),
                       QPointF(cx + math.cos(ang) * r1, cy + math.sin(ang) * r1))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawEllipse(QPointF(cx, cy), s * 0.12, s * 0.12)
    elif kind == "chatgpt":
        c = col if muted else col
        pen(s * 0.085, c)
        for i in range(6):
            ang = i * math.pi / 3
            p.save()
            p.translate(cx, cy)
            p.rotate(math.degrees(ang))
            p.drawRoundedRect(QRectF(-s * 0.16, -s * 0.42, s * 0.32, s * 0.54), s * 0.16, s * 0.16)
            p.restore()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawEllipse(QPointF(cx, cy), s * 0.12, s * 0.12)
    elif kind == "gemini":
        c = col if muted else QColor("#4E8DF5")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        path = QPainterPath()
        k = s * 0.46
        path.moveTo(cx, cy - k)
        path.quadTo(cx + k * 0.18, cy - k * 0.18, cx + k, cy)
        path.quadTo(cx + k * 0.18, cy + k * 0.18, cx, cy + k)
        path.quadTo(cx - k * 0.18, cy + k * 0.18, cx - k, cy)
        path.quadTo(cx - k * 0.18, cy - k * 0.18, cx, cy - k)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "freebuff":
        c = col if muted else QColor("#F4F2EE")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawEllipse(QPointF(cx, cy), s * 0.44, s * 0.44)
        pen(s * 0.10, QColor(18, 18, 22, 255))
        path = QPainterPath()
        path.moveTo(cx + s * 0.08, cy - s * 0.26)
        path.lineTo(cx - s * 0.16, cy + s * 0.03)
        path.lineTo(cx + s * 0.02, cy + s * 0.03)
        path.lineTo(cx - s * 0.08, cy + s * 0.27)
        p.drawPath(path)
    else:
        draw_glyph(p, QRectF(cx - s / 2, cy - s / 2, s, s), "globe", s * 0.88, col)
    p.restore()


# ====================================================================== GlassCard
class GlassCard(QWidget):
    """Translucent card tile with hover/press feedback; can host child widgets."""

    clicked = Signal()

    def __init__(self, parent=None, radius: float = 14, clickable: bool = False,
                 fill: QColor | None = None, border: QColor | None = None):
        super().__init__(parent)
        self._radius = float(radius)
        self._clickable = bool(clickable)
        self._fill = fill if fill is not None else QColor(255, 255, 255, 18)
        self._border = border
        self._hover = self._pressed = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_clickable(self, on: bool):
        self._clickable = bool(on)
        self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)

    def set_fill(self, color):
        self._fill = QColor(color) if not isinstance(color, QColor) else QColor(color)
        self.update()

    def enterEvent(self, e):
        if self._clickable:
            self._hover = True
            self.update()

    def leaveEvent(self, e):
        self._hover = self._pressed = False
        self.update()

    def mousePressEvent(self, e):
        if self._clickable and e.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self.update()
            e.accept()
        else:
            e.ignore()

    def mouseReleaseEvent(self, e):
        if self._clickable and e.button() == Qt.MouseButton.LeftButton:
            was = self._pressed
            self._pressed = False
            self.update()
            if was and self.rect().contains(e.position().toPoint()):
                self.clicked.emit()
            e.accept()

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        fill = QColor(self._fill)
        if self._clickable and self._hover:
            fill.setAlpha(min(255, fill.alpha() + 16))
        if self._pressed:
            fill.setAlpha(min(255, fill.alpha() + 22))
        border = self._border
        if border is None:
            pen = QPen(QBrush(liquid_gradient(LIQUID_ELEMENT_BORDER_STOPS)), 1.0)
        else:
            pen = QPen(QColor(border), 1.0)
        p.setPen(pen)
        p.setBrush(fill)
        p.drawRoundedRect(r, self._radius, self._radius)
        p.end()


# ====================================================================== ArtWidget
class ArtWidget(QWidget):
    """Rounded album-art tile with a white frost placeholder."""

    def __init__(self, parent=None, size: int = 74, radius: float = 16):
        super().__init__(parent)
        self._pm = QPixmap()
        self._radius = float(radius)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_pixmap(self, pm):
        self._pm = pm if pm is not None else QPixmap()
        self.update()

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0, 0, w, h)
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        if not self._pm.isNull():
            p.save()
            p.setClipPath(path)
            p.drawPixmap(0, 0, self._pm)
            p.restore()
        else:
            p.fillPath(path, QColor(255, 255, 255, 24))
            p.save()
            p.setClipPath(path)
            sheen = QLinearGradient(0, 0, 0, h * 0.65)
            sheen.setColorAt(0.0, QColor(255, 255, 255, 36))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(QRectF(0, 0, w, h * 0.65), QBrush(sheen))
            p.restore()
            draw_glyph(p, rect, "music", w * 0.34, QColor(244, 242, 238, 215))
        p.setPen(QPen(QColor(255, 255, 255, 70), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


# ====================================================================== IconButton
class IconButton(QWidget):
    clicked = Signal()

    def __init__(self, glyph_key: str, size: int = 30, glyph_size: float = 15, parent=None, *,
                 style: str = "plain", hover_bg=(255, 255, 255, 46), glyph_color="#F4F2EE",
                 tooltip: str | None = None, brand: str | None = None):
        super().__init__(parent)
        self._glyph = glyph_key
        self._brand = brand
        self._glyph_size = glyph_size
        self._style = style  # plain | primary | accent
        self._hover_bg = QColor(*hover_bg) if isinstance(hover_bg, tuple) else QColor(hover_bg)
        self._glyph_color = QColor(glyph_color)
        self._hover = False
        self._pressed = False
        self._active = True
        self._hovered_bg = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        if tooltip:
            self.setToolTip(tooltip)

    def set_glyph(self, key: str, brand: str | None = None):
        if key != self._glyph or brand != self._brand:
            self._glyph = key
            self._brand = brand
            self.update()

    def set_active(self, on: bool):
        on = bool(on)
        if on != self._active:
            self._active = on
            self.update()

    def set_glyph_color(self, color):
        self._glyph_color = QColor(color)
        self.update()

    def set_style(self, style: str):
        self._style = style
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self._pressed = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._active:
            self._pressed = True
            self.update()
            e.accept()
        else:
            e.ignore()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            was = self._pressed
            self._pressed = False
            self.update()
            if was and self._active and self.rect().contains(e.position().toPoint()):
                self.clicked.emit()
            e.accept()

    def _draw_mark(self, p, size, color):
        if self._brand:
            draw_brand_icon(p, self.width() / 2.0, self.height() / 2.0, size, self._brand, color)
        else:
            draw_glyph(p, QRectF(self.rect()), self._glyph, size, color)

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        if self._style == "primary":
            base = QColor(244, 242, 238, 255 if self._active else 100)
            if self._hover and self._active:
                base = QColor(255, 255, 255, 255)
            if self._pressed and self._active:
                base = QColor(222, 220, 215, 255)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(base)
            p.drawEllipse(r)
            self._draw_mark(p, self._glyph_size, QColor(12, 12, 14, 255 if self._active else 140))
        elif self._style == "accent":
            base = QColor(244, 242, 238, 255 if self._active else 90)
            if self._hover and self._active:
                base = QColor(255, 255, 255, 255)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(base)
            p.drawEllipse(r)
            if self._pressed and self._active:
                p.setBrush(QColor(0, 0, 0, 30))
                p.drawEllipse(r)
            self._draw_mark(p, self._glyph_size, QColor(12, 12, 14, 255 if self._active else 150))
        elif self._style == "glass":
            if self._hover and self._active:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 44))
                p.drawEllipse(r)
            self._draw_mark(p, self._glyph_size, QColor(self._glyph_color if self._active else 90))
        else:
            if self._hover and self._active:
                p.setPen(Qt.PenStyle.NoPen)
                bg = QColor(GLASS_PRESSED if self._pressed else self._hover_bg)
                p.setBrush(bg)
                rad = min(12.0, r.height() * 0.34)
                p.drawRoundedRect(r, rad, rad)
            gcol = QColor(self._glyph_color)
            if not self._active:
                gcol.setAlpha(85)
            elif self._hover:
                gcol = QColor(255, 255, 255)
            self._draw_mark(p, self._glyph_size, gcol)
        p.end()


# ====================================================================== PillButton
class PillButton(QWidget):
    clicked = Signal()

    def __init__(self, text: str, kind: str = "ghost", parent=None, *, height: int = 30,
                 font_size: float = 12, min_width: int = 0, icon: str | None = None,
                 brand: str | None = None, tooltip: str | None = None, pad: int = 26,
                 bold: bool = True):
        super().__init__(parent)
        self._text = text
        self._kind = kind  # ghost | primary | soft | danger | success
        self._h = height
        self._font_size = font_size
        self._min_w = min_width
        self._icon = icon
        self._brand = brand
        self._pad = pad
        self._bold = bold
        self._hover = False
        self._pressed = False
        self._active = True
        self._checked = False
        self._fixed_w = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(height)
        self._resize_to_text()
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        if tooltip:
            self.setToolTip(tooltip)

    def _weight(self):
        return QFont.Weight.DemiBold if self._bold else QFont.Weight.Normal

    def _resize_to_text(self):
        fm = QFontMetrics(ui_font(self._font_size, self._weight()))
        w = fm.horizontalAdvance(self._text) + self._pad
        if self._icon or self._brand:
            w += 19
        w = max(self._min_w, w)
        if self._fixed_w:
            w = self._fixed_w
        self.setFixedWidth(int(round(w)))

    def set_fixed_width(self, w: int | None):
        self._fixed_w = w
        self._resize_to_text()

    def set_text(self, text: str):
        if text != self._text:
            self._text = text
            self._resize_to_text()
            self.update()

    def set_kind(self, kind: str):
        if kind != self._kind:
            self._kind = kind
            self.update()

    def set_active(self, on: bool):
        on = bool(on)
        if on != self._active:
            self._active = on
            self.update()

    def set_checked(self, on: bool):
        on = bool(on)
        if on != self._checked:
            self._checked = on
            # primary/soft visual follows checked state when used as toggle
            self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self._pressed = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._active:
            self._pressed = True
            self.update()
            e.accept()
        else:
            e.ignore()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            was = self._pressed
            self._pressed = False
            self.update()
            if was and self._active and self.rect().contains(e.position().toPoint()):
                self.clicked.emit()
            e.accept()

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        rad = self._h / 2.0
        a = 255 if self._active else 100
        kind = self._kind
        if kind == "primary":
            col = QColor(244, 242, 238, a)
            if self._hover and self._active:
                col = QColor(255, 255, 255, 255)
            if self._pressed and self._active:
                col = QColor(224, 222, 217, 255)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(r, rad, rad)
            tcol = QColor(12, 12, 14, a)
        elif kind == "danger":
            col = QColor(255, 69, 58, 34 if self._active else 16)
            if self._hover and self._active:
                col = QColor(255, 69, 58, 58)
            bd = QColor(255, 120, 110, 70 if self._active else 30)
            p.setPen(QPen(bd, 1.0))
            p.setBrush(col)
            p.drawRoundedRect(r, rad, rad)
            tcol = QColor(255, 145, 136, a)
        elif kind == "success":
            col = QColor(48, 209, 88, 46 if self._active else 20)
            if self._hover and self._active:
                col = QColor(48, 209, 88, 72)
            bd = QColor(118, 255, 156, 70)
            p.setPen(QPen(bd, 1.0))
            p.setBrush(col)
            p.drawRoundedRect(r, rad, rad)
            tcol = QColor(244, 242, 238, a)
        else:
            if kind == "soft":
                bg = QColor(255, 255, 255, 58 if self._active else 24)
                bd = QColor(255, 255, 255, 72 if self._active else 32)
                tcol = QColor(244, 242, 238, a)
            else:  # ghost
                bg = QColor(255, 255, 255, 30 if self._active else 12)
                bd = QColor(255, 255, 255, 26 if self._active else 10)
                tcol = QColor(244, 242, 238, 238 if self._active else 110)
            if self._hover and self._active:
                bg = QColor(bg.red(), bg.green(), bg.blue(), min(255, bg.alpha() + 22))
            if self._pressed and self._active:
                bg = QColor(bg.red(), bg.green(), bg.blue(), min(255, bg.alpha() + 18))
            p.setPen(QPen(bd, 1.0))
            p.setBrush(bg)
            p.drawRoundedRect(r, rad, rad)
        f = ui_font(self._font_size, self._weight())
        fm = QFontMetrics(f)
        has_icon = bool(self._icon or self._brand)
        tw = fm.horizontalAdvance(self._text)
        icon_w = 17 if has_icon else 0
        total = tw + icon_w
        x = (self.width() - total) / 2.0
        if has_icon:
            if self._brand:
                draw_brand_icon(p, x + 7.5, self.height() / 2.0, 12.5, self._brand, tcol)
            else:
                draw_glyph(p, QRectF(x - 2, 0, 16, self.height()), self._icon, self._font_size + 1, tcol)
            x += icon_w
        p.setFont(f)
        p.setPen(tcol)
        p.drawText(QRectF(x, 0, tw + 6, self.height()),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._text)
        p.end()


# ====================================================================== ToggleSwitch
class ToggleSwitch(QWidget):
    toggled = Signal(bool)

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self._checked = bool(checked)
        self._hover = False
        self._off_label = ""
        self.setFixedSize(42, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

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

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self._checked = not self._checked
            self.update()
            self.toggled.emit(self._checked)

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 62 if self._checked else 34))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 6
        x = r.right() - d - 3 if self._checked else r.left() + 3
        p.setBrush(QColor(255, 255, 255, 245))
        p.drawEllipse(QRectF(x, r.top() + 3, d, d))
        p.end()


# ====================================================================== sliders
class AccentSlider(QWidget):
    """Thin neutral slider (0..100) with hover/drag feedback."""

    valueChanged = Signal(float)
    released = Signal(float)
    pressed = Signal()

    def __init__(self, parent=None, maximum: float = 100.0, value: float = 0.0, height: int = 24):
        super().__init__(parent)
        self._max = float(maximum)
        self._value = max(0.0, min(self._max, float(value)))
        self._hover = False
        self._drag = False
        self._active = True
        self._pad = 8.0
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def value(self) -> float:
        return self._value

    def set_value(self, v: float, emit: bool = False):
        v = max(0.0, min(self._max, float(v)))
        if abs(v - self._value) < 1e-6:
            return
        self._value = v
        self.update()
        if emit:
            self.valueChanged.emit(self._value)

    def set_active(self, on: bool):
        on = bool(on)
        if on == self._active:
            return
        self._active = on
        self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)
        self.update()

    def is_dragging(self) -> bool:
        return self._drag

    def _x_from_value(self, v: float) -> float:
        span = max(1.0, self.width() - 2 * self._pad)
        return self._pad + span * (v / self._max)

    def _value_from_x(self, x: float) -> float:
        span = max(1.0, self.width() - 2 * self._pad)
        return max(0.0, min(self._max, (x - self._pad) / span * self._max))

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._active:
            self._drag = True
            self.pressed.emit()
            self.set_value(self._value_from_x(e.position().x()), emit=True)
            self.grabMouse()
            e.accept()
        else:
            e.ignore()

    def mouseMoveEvent(self, e):
        if self._drag:
            self.set_value(self._value_from_x(e.position().x()), emit=True)
            e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._drag:
            self._drag = False
            self.set_value(self._value_from_x(e.position().x()), emit=True)
            self.releaseMouse()
            self.released.emit(self._value)
            self.update()
            e.accept()

    def wheelEvent(self, e):
        if not self._active:
            return
        step = max(1.0, self._max * 0.04)
        delta = e.angleDelta().y() / 120.0
        self.set_value(self._value + delta * step, emit=True)
        self.released.emit(self._value)
        e.accept()

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = self.width(), self.height()
        cy = h / 2.0
        x0, x1 = self._pad, w - self._pad
        kx = self._x_from_value(self._value)
        track_h = 4.0
        active = self._active
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 38 if active else 16))
        p.drawRoundedRect(QRectF(x0, cy - track_h / 2, x1 - x0, track_h), track_h / 2, track_h / 2)
        if kx > x0 + 1:
            p.setBrush(QColor(244, 242, 238, 240 if active else 120))
            p.drawRoundedRect(QRectF(x0, cy - track_h / 2, kx - x0, track_h), track_h / 2, track_h / 2)
        r = 6.5 if (self._drag or self._hover) and active else 5.5
        if active and (self._hover or self._drag):
            p.setBrush(QColor(255, 255, 255, 42))
            p.drawEllipse(QPointF(kx, cy), r + 4.5, r + 4.5)
        p.setBrush(QColor(255, 255, 255, 255 if active else 120))
        p.drawEllipse(QPointF(kx, cy), r, r)
        p.end()


class SeekSlider(QWidget):
    """Seek bar for the current media session (times in seconds)."""

    seekRequested = Signal(float)
    previewChanged = Signal(float)
    dragStarted = Signal()
    dragEnded = Signal()

    def __init__(self, parent=None, height: int = 26):
        super().__init__(parent)
        self._pos = 0.0
        self._dur = 0.0
        self._drag = False
        self._drag_pos = 0.0
        self._hover = False
        self._active = False
        self._pad = 4.0
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_state(self, pos: float, dur: float):
        if not self._drag:
            self._pos = max(0.0, float(pos))
            self._dur = max(0.0, float(dur))
            self.update()

    def set_active(self, on: bool):
        on = bool(on)
        if on != self._active:
            self._active = on
            self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)
            self.update()

    def _x_from_pos(self, pos: float) -> float:
        span = max(1.0, self.width() - 2 * self._pad)
        if self._dur <= 0:
            return self._pad
        return self._pad + span * max(0.0, min(1.0, pos / self._dur))

    def _pos_from_x(self, x: float) -> float:
        span = max(1.0, self.width() - 2 * self._pad)
        return max(0.0, min(1.0, (x - self._pad) / span)) * self._dur

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._active and self._dur > 0:
            self._drag = True
            self._drag_pos = self._pos_from_x(e.position().x())
            self.dragStarted.emit()
            self.previewChanged.emit(self._drag_pos)
            self.grabMouse()
            self.update()
            e.accept()
        else:
            e.ignore()

    def mouseMoveEvent(self, e):
        if self._drag:
            self._drag_pos = self._pos_from_x(e.position().x())
            self.previewChanged.emit(self._drag_pos)
            self.update()
            e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._drag:
            self._drag_pos = self._pos_from_x(e.position().x())
            self._drag = False
            self.releaseMouse()
            self._pos = self._drag_pos
            self.seekRequested.emit(self._drag_pos)
            self.dragEnded.emit()
            self.update()
            e.accept()

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = self.width(), self.height()
        cy = h / 2.0
        x0, x1 = self._pad, w - self._pad
        active = self._active and self._dur > 0
        pos = self._drag_pos if self._drag else self._pos
        kx = self._x_from_pos(pos)
        track_h = 4.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 46 if active else 22))
        p.drawRoundedRect(QRectF(x0, cy - track_h / 2, x1 - x0, track_h), track_h / 2, track_h / 2)
        if kx > x0 + 1:
            p.setBrush(QColor(244, 242, 238, 240 if active else 100))
            p.drawRoundedRect(QRectF(x0, cy - track_h / 2, kx - x0, track_h), track_h / 2, track_h / 2)
        if active:
            r = 6.5 if (self._hover or self._drag) else 4.0
            if self._hover or self._drag:
                p.setBrush(QColor(255, 255, 255, 46))
                p.drawEllipse(QPointF(kx, cy), r + 4.5, r + 4.5)
            p.setBrush(QColor(255, 255, 255, 255))
            p.drawEllipse(QPointF(kx, cy), r, r)
        p.end()


class WaveSeekSlider(SeekSlider):
    """OpenPixel-style wave progress bar used by the Music panel."""

    def __init__(self, parent=None, height: int = 26):
        super().__init__(parent, height)
        self._phase = 0.0
        self._playing = False
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)

    def set_playing(self, on: bool):
        self._playing = bool(on)
        if on:
            if self.isVisible():
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, e):
        super().showEvent(e)
        if self._playing:
            self._timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()

    def _tick(self):
        self._phase += 0.22
        self.update()

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = self.width(), self.height()
        cy = h / 2.0
        x0, x1 = self._pad, w - self._pad
        active = self._active and self._dur > 0
        pos = self._drag_pos if self._drag else self._pos
        frac = 0.0 if self._dur <= 0 else max(0.0, min(1.0, pos / self._dur))
        kx = x0 + (x1 - x0) * frac
        base_col = QColor(255, 255, 255, 86 if active else 48)
        p.setPen(QPen(base_col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x0, cy), QPointF(x1, cy))
        if active and frac > 0.001:
            # soft filled region with a gentle wave along its top edge
            path = QPainterPath()
            path.moveTo(x0, cy)
            n = max(8, int((kx - x0) / 4))
            amp = 2.2 if self._playing else 1.0
            for i in range(n + 1):
                x = x0 + (kx - x0) * i / n
                y = cy - amp * math.sin((x - x0) * 0.16 - self._phase) * math.sin(math.pi * i / n)
                path.lineTo(x, y)
            path.lineTo(kx, cy + 1.5)
            path.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 42))
            p.drawPath(path)
            # bright wave stroke
            wave = QPainterPath()
            for i in range(n + 1):
                x = x0 + (kx - x0) * i / n
                env = math.sin(math.pi * i / n) if n else 0
                y = cy - (3.2 if self._playing else 1.5) * env * math.sin((x - x0) * 0.20 - self._phase)
                if i == 0:
                    wave.moveTo(x, y)
                else:
                    wave.lineTo(x, y)
            p.setPen(QPen(QColor(255, 255, 255, 245), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(wave)
        if active:
            r = 5.5 if (self._hover or self._drag) else 3.8
            if self._hover or self._drag:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 48))
                p.drawEllipse(QPointF(kx, cy), r + 4.5, r + 4.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 255))
            p.drawEllipse(QPointF(kx, cy), r, r)
        p.end()


# ====================================================================== Visualizer
class VisualizerWidget(QWidget):
    """Smooth animated equalizer bars (neutral white)."""

    def __init__(self, parent=None, bars: int = 28):
        super().__init__(parent)
        self._n = max(4, bars)
        self._vals = [0.04] * self._n
        self._targets = [0.04] * self._n
        self._playing = False
        self._idle_ticks = 0
        self._rng = random.Random(7)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setMinimumHeight(24)

    def set_playing(self, on: bool):
        on = bool(on)
        if on == self._playing:
            return
        self._playing = on
        if on:
            self._idle_ticks = 0
            if self.isVisible():
                self._timer.start()
        else:
            self._idle_ticks = 10
            if not self._timer.isActive() and self.isVisible():
                self._timer.start()
        self.update()

    def _tick(self):
        n = self._n
        for i in range(n):
            if self._playing:
                env = 0.42 + 0.58 * (math.sin(math.pi * (i + 0.5) / n) ** 0.6)
                tgt = env * (0.22 + 0.78 * self._rng.random())
                tgt = min(1.0, tgt)
            else:
                tgt = 0.035
            self._targets[i] = tgt
            self._vals[i] += (tgt - self._vals[i]) * 0.34
        self.update()
        if not self._playing:
            self._idle_ticks -= 1
            if self._idle_ticks <= 0:
                self._timer.stop()

    def showEvent(self, e):
        super().showEvent(e)
        if self._playing and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = self.width(), self.height()
        n = self._n
        if w <= 4 or h <= 4:
            p.end()
            return
        gap = max(2.0, (w / n) * 0.45)
        bw = (w - gap * (n - 1)) / n
        if bw < 1.2:
            bw = max(1.2, (w / n) * 0.55)
            gap = max(0.5, (w - bw * n) / max(1, n - 1))
        grad = QLinearGradient(0, 0, w, 0)
        grad.setColorAt(0.0, QColor(255, 255, 255, 150))
        grad.setColorAt(0.5, QColor(255, 255, 255, 240))
        grad.setColorAt(1.0, QColor(255, 255, 255, 170))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(grad))
        cy = h / 2.0
        rad = min(bw / 2.0, 3.5)
        for i, v in enumerate(self._vals):
            bh = max(bw * 0.85, v * (h - 6))
            x = i * (bw + gap)
            p.drawRoundedRect(QRectF(x, cy - bh / 2.0, bw, bh), rad, rad)
        p.end()


# ====================================================================== legacy TabButton / TabBar (neutral chips)
class TabButton(QWidget):
    clicked = Signal(str)

    def __init__(self, key: str, icon_key: str, label: str, parent=None):
        super().__init__(parent)
        self.key = key
        self._icon = icon_key
        self._label = label
        self._active = False
        self._hover = False
        self._pressed = False
        self.setFixedHeight(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_active(self, on: bool):
        if on != self._active:
            self._active = on
            self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self._pressed = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self.update()
            e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            was = self._pressed
            self._pressed = False
            self.update()
            if was and self.rect().contains(e.position().toPoint()):
                self.clicked.emit(self.key)
            e.accept()

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        rad = 14.0
        if self._active:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(244, 242, 238))
            p.drawRoundedRect(r, rad, rad)
            fg = QColor(12, 12, 14)
        else:
            if self._hover:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 34))
                p.drawRoundedRect(r, rad, rad)
            fg = QColor(244, 242, 238, 230 if self._hover else 170)
        f = ui_font(12, QFont.Weight.DemiBold if self._active else QFont.Weight.Medium)
        fm = QFontMetrics(f)
        tw = fm.horizontalAdvance(self._label)
        total = 15 + 5 + tw
        x = (self.width() - total) / 2.0
        draw_glyph(p, QRectF(x - 1, 0, 16, self.height()), self._icon, 13, fg)
        p.setFont(f)
        p.setPen(fg)
        p.drawText(QRectF(x + 19, 0, tw + 4, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._label)
        p.end()


class TabBar(QWidget):
    selected = Signal(str)

    def __init__(self, tabs, parent=None):
        super().__init__(parent)
        self.buttons = {}
        self.current = tabs[0][0]
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        for key, icon_key, label in tabs:
            b = TabButton(key, icon_key, label, self)
            b.clicked.connect(self._on_click)
            lay.addWidget(b, 1)
            self.buttons[key] = b
        self.buttons[self.current].set_active(True)

    def _on_click(self, key: str):
        if key != self.current:
            self.set_current(key)
            self.selected.emit(key)

    def set_current(self, key: str):
        if key not in self.buttons:
            return
        self.current = key
        for k, b in self.buttons.items():
            b.set_active(k == key)


# ====================================================================== TopTabBar (OpenPixel icon-only top bar)
class _MiniTab:
    """Compatibility shim so old code/tests expecting tabs.buttons[key].set_active work."""

    def __init__(self, bar, key):
        self._bar = bar
        self.key = key

    def set_active(self, on: bool):
        if on:
            self._bar.set_current(self.key)


class TopTabBar(QWidget):
    selected = Signal(str)
    settingsClicked = Signal()

    def __init__(self, tabs, parent=None):
        """tabs: list of (key, icon_spec, label). icon_spec is a glyph key or ('brand', kind)."""
        super().__init__(parent)
        self.tabs = list(tabs)
        self.current = self.tabs[0][0]
        self._hover = -1
        self._gear_hover = False
        self.badges = {}       # key -> QColor (small dot on icon top-right)
        self.mic_status = None  # (QColor, label) drawn at top-left
        self.buttons = {k: _MiniTab(self, k) for k, _, _ in self.tabs}
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedHeight(32)
        self._hit = []         # [(key, QRectF)] including ('__settings__', rect)
        self._tip_text = ""
        self._tip_x = 0.0
        self._tip_shown = False
        self._tip_timer = QTimer(self)
        self._tip_timer.setSingleShot(True)
        self._tip_timer.setInterval(520)
        self._tip_timer.timeout.connect(self._show_tip)
        self._layout_hits()

    def _show_tip(self):
        if self._tip_text and (self._hover >= 0 or self._gear_hover):
            self._tip_shown = True
            self.update()

    def _schedule_tip(self, text: str, x: float):
        if text != self._tip_text:
            self._tip_text = text
            self._tip_x = float(x)
            self._tip_shown = False
            self._tip_timer.stop()
            if text:
                self._tip_timer.start()
            self.update()
        else:
            self._tip_x = float(x)

    def _hide_tip(self):
        self._tip_timer.stop()
        self._tip_text = ""
        self._tip_shown = False
        self.update()

    def _metrics(self):
        n = max(1, len(self.tabs))
        w = max(120, self.width())
        hscale = 1.0
        max_row = max(80.0, w - 66.0)
        desired = 22.0 * hscale
        spacing = max(12.0, min(max(21.0, desired), max_row / n))
        hit_w = max(12.0, min(34.0, spacing))
        tab_start = max(18.0, w * 0.5 - (n * spacing + 10.0) * 0.5)
        tab_y = 12.0
        gear_x = min(w - 16.0, tab_start + n * spacing + 10.0)
        return spacing, hit_w, tab_start, tab_y, gear_x

    def _layout_hits(self):
        spacing, hit_w, tab_start, tab_y, gear_x = self._metrics()
        hits = []
        for i, (key, _, _) in enumerate(self.tabs):
            cx = tab_start + i * spacing
            hits.append((key, QRectF(cx - hit_w * 0.5, 0.0, hit_w, 27.0)))
        hits.append(("__settings__", QRectF(gear_x - 12.0, 0.0, 24.0, 27.0)))
        self._hit = hits

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._layout_hits()

    def set_current(self, key: str):
        if key not in self.buttons:
            return
        if key != self.current:
            self.current = key
            self.update()

    def set_badge(self, key: str, color):
        if color is None:
            self.badges.pop(key, None)
        else:
            self.badges[key] = QColor(color)
        self.update()

    def set_mic_status(self, color, label: str = ""):
        self.mic_status = (QColor(color), label) if color is not None else None
        self.update()

    def _index_at(self, pos):
        for key, r in self._hit:
            if r.contains(pos):
                return key
        return None

    def mouseMoveEvent(self, e):
        key = self._index_at(e.position())
        idx = -1
        gear = False
        if key == "__settings__":
            gear = True
        elif key is not None:
            for i, (k, _, _) in enumerate(self.tabs):
                if k == key:
                    idx = i
                    break
        self.setCursor(Qt.CursorShape.PointingHandCursor if key else Qt.CursorShape.ArrowCursor)
        if idx != self._hover or gear != self._gear_hover:
            self._hover = idx
            self._gear_hover = gear
            self.update()
        if key and key != "__settings__":
            label = next((lbl for k, _, lbl in self.tabs if k == key), "")
            tx = 0.0
            spacing, _hw, tab_start, _ty, _gx = self._metrics()
            for i, (k, _, _) in enumerate(self.tabs):
                if k == key:
                    tx = tab_start + i * spacing
                    break
            self._schedule_tip(label, tx)
        elif key == "__settings__":
            self._schedule_tip("Settings", self._metrics()[4])
        else:
            self._schedule_tip("", 0.0)

    def leaveEvent(self, e):
        self._hover = -1
        self._gear_hover = False
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._hide_tip()
        self.update()

    def hideEvent(self, e):
        self._hide_tip()
        super().hideEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self._hide_tip()
        key = self._index_at(e.position())
        if key == "__settings__":
            self.settingsClicked.emit()
        elif key is not None:
            if key != self.current:
                self.set_current(key)
                self.selected.emit(key)
        e.accept()

    def paintEvent(self, e):
        p = prep_painter(self)
        self._layout_hits()
        spacing, hit_w, tab_start, tab_y, gear_x = self._metrics()
        w = self.width()
        paper = QColor(244, 242, 238)

        # top-left live mic / Discord VC indicator
        if self.mic_status is not None and tab_start > 30.0:
            mc, label = self.mic_status
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(mc)
            p.drawEllipse(QPointF(12.0, tab_y), 4.2, 4.2)
            if label:
                f = ui_font(8.6, QFont.Weight.DemiBold)
                fm = QFontMetrics(f)
                avail = max(0.0, (tab_start - 10.0) - 22.0)
                tw = min(avail - 10.0, fm.horizontalAdvance(label))
                if tw >= 14.0:
                    pill = QRectF(20.0, tab_y - 8.5, tw + 14.0, 17.0)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(mc.red(), mc.green(), mc.blue(), 34))
                    p.drawRoundedRect(pill, 8.5, 8.5)
                    p.setPen(QPen(QColor(mc.red(), mc.green(), mc.blue(), 80), 0.9))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(pill, 8.5, 8.5)
                    p.setFont(f)
                    p.setPen(paper)
                    p.drawText(pill.adjusted(5, 0, -4, 0), int(Qt.AlignmentFlag.AlignCenter),
                               elide(fm, label, avail - 12.0))

        for i, (key, spec, label) in enumerate(self.tabs):
            cx = tab_start + i * spacing
            active = key == self.current
            hovered = i == self._hover
            col = QColor(paper)
            if active:
                col.setAlpha(255)
            elif hovered:
                col.setAlpha(170)
            else:
                col.setAlpha(102)
            if isinstance(spec, (tuple, list)) and spec and spec[0] == "brand":
                draw_brand_icon(p, cx, tab_y, 15.0 * 0.88, spec[1], col, muted=True)
            else:
                gsize = min(15.0, max(11.5, spacing - 2.5))
                draw_glyph(p, QRectF(cx - 9, tab_y - 8, 18, 16), str(spec), gsize, col)
            if active:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(paper)
                p.drawRect(QRectF(cx - 1.32, tab_y + 9.84, 2.64, 2.64))
            dot = self.badges.get(key)
            if dot is not None:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(dot)
                p.drawEllipse(QPointF(cx + 5.6, tab_y - 5.0), 2.7, 2.7)

        # divider + gear
        div_x = gear_x - 9.5
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(244, 242, 238, 46 + (26 if self._gear_hover else 0)))
        p.drawRect(QRectF(div_x, tab_y - 5.4, 1.0, 10.8))
        gcol = QColor(paper)
        gcol.setAlpha(160 if self._gear_hover else 102)
        draw_glyph(p, QRectF(gear_x - 9, tab_y - 8, 18, 16), "settings", 14.2, gcol)

        # small hover label pill drawn in-widget (no native tooltip window, so it
        # can never steal clicks or leak across the active pane)
        if self._tip_shown and self._tip_text:
            f = ui_font(8.6, QFont.Weight.DemiBold)
            fm = QFontMetrics(f)
            tw = fm.horizontalAdvance(self._tip_text)
            pw = tw + 15.0
            px = max(4.0, min(float(w) - pw - 4.0, self._tip_x - pw / 2.0))
            tr = QRectF(px, 17.0, pw, 14.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(13, 14, 19, 238))
            p.drawRoundedRect(tr, 7.0, 7.0)
            p.setPen(QPen(QColor(255, 255, 255, 72), 0.9))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(tr, 7.0, 7.0)
            p.setFont(f)
            p.setPen(QColor(244, 242, 238))
            p.drawText(tr, int(Qt.AlignmentFlag.AlignCenter), self._tip_text)
        p.end()


# ====================================================================== EmptyHint
class EmptyHint(QWidget):
    def __init__(self, glyph_key: str, title: str, subtitle: str, parent=None, dashed: bool = False):
        super().__init__(parent)
        self._glyph = glyph_key
        self._title = title
        self._sub = subtitle
        self._dashed = dashed
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = self.width(), self.height()
        if self._dashed:
            pen = QPen(QColor(255, 255, 255, 78), 1.3, Qt.PenStyle.DashLine)
            pen.setDashPattern([5, 4])
            p.setPen(pen)
            p.setBrush(QColor(255, 255, 255, 8))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), 17, 17)
        cx = w / 2.0
        cy = h / 2.0 - (24 if self._sub else 8)
        if self._glyph == "shelf":
            # three soft overlapping file tiles, like OpenPixel's shelf drop art
            for i, (dx, dy, rot) in enumerate(((-25, 4, -10), (0, -2, 0), (25, 4, 10))):
                p.save()
                p.translate(cx + dx, cy + dy)
                p.rotate(rot)
                r = QRectF(-14, -17, 28, 34)
                p.setPen(QPen(QColor(255, 255, 255, 120), 1.1))
                p.setBrush(QColor(255, 255, 255, 56 if i == 1 else 34))
                p.drawRoundedRect(r, 7, 7)
                p.restore()
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 26))
            p.drawEllipse(QPointF(cx, cy), 25, 25)
            draw_glyph(p, QRectF(cx - 17, cy - 17, 34, 34), self._glyph, 23, QColor(244, 242, 238, 215))
        ty = cy + (44 if self._sub else 31)
        if self._title:
            p.setFont(ui_font(14.5, QFont.Weight.DemiBold))
            p.setPen(QColor(244, 242, 238))
            p.drawText(QRectF(0, ty, w, 22), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), self._title)
        if self._sub:
            p.setFont(ui_font(11.5))
            p.setPen(QColor(206, 203, 196))
            p.drawText(QRectF(18, ty + 24, w - 36, 40),
                       int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap), self._sub)
        p.end()


# ====================================================================== Toast
class Toast(QWidget):
    """Click-through floating pill used for short notifications."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool |
                         Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput |
                         Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._text = ""
        self._kind = "info"
        self._opacity = 0.0
        self._anim = QPropertyAnimation(self, b"opacity", self)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._on_anim_done)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(lambda: self._animate_to(0.0, 200))
        self._target = 0.0

    def _get_opacity(self):
        return self._opacity

    def _set_opacity(self, v):
        self._opacity = float(v)
        self.update()

    opacity = Property(float, _get_opacity, _set_opacity)

    def _animate_to(self, target: float, dur: int):
        self._target = target
        self._anim.stop()
        self._anim.setStartValue(self._opacity)
        self._anim.setEndValue(target)
        self._anim.setDuration(dur)
        self._anim.start()

    def _on_anim_done(self):
        if self._target <= 0.01:
            self.hide()

    def show_message(self, text: str, anchor_global: QPoint, kind: str = "info", duration: int = 2200):
        self._text = text
        self._kind = kind
        fm = QFontMetrics(ui_font(12.5, QFont.Weight.DemiBold))
        w = min(560, fm.horizontalAdvance(text) + 66)
        h = 38
        self.resize(w, h)
        x = anchor_global.x() - w // 2
        y = anchor_global.y()
        try:
            from PySide6.QtGui import QGuiApplication
            scr = QGuiApplication.screenAt(anchor_global) or QGuiApplication.primaryScreen()
            g = scr.geometry()
            x = max(g.left() + 10, min(g.right() - w - 10, x))
            y = max(g.top() + 6, min(g.bottom() - h - 10, y))
        except Exception:
            pass
        self.move(x, y)
        self._hide_timer.stop()
        self.show()
        self.raise_()
        self._animate_to(1.0, 150)
        self._hide_timer.start(duration)

    def paintEvent(self, e):
        p = prep_painter(self)
        p.setOpacity(max(0.0, min(1.0, self._opacity)))
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 70))
        p.drawRoundedRect(r.adjusted(1, 3, -1, 1), 19, 19)
        p.setPen(liquid_border_pen(1.0, LIQUID_ELEMENT_BORDER_STOPS))
        p.setBrush(QColor(21, 22, 27, 236))
        p.drawRoundedRect(r, 19, 19)
        dot = {"info": QColor(244, 242, 238), "success": QColor(GREEN), "warn": QColor(AMBER)}.get(self._kind, QColor(244, 242, 238))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(dot.red(), dot.green(), dot.blue(), 52))
        p.drawEllipse(QPointF(24, self.height() / 2.0), 8, 8)
        p.setBrush(dot)
        p.drawEllipse(QPointF(24, self.height() / 2.0), 4.0, 4.0)
        p.setFont(ui_font(12.5, QFont.Weight.DemiBold))
        p.setPen(QColor(244, 242, 238))
        p.drawText(QRectF(41, 0, self.width() - 54, self.height()),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._text)
        p.end()
