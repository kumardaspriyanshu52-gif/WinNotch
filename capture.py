"""Screenshot capture helpers: region selector overlay, active window, full screen."""
from __future__ import annotations

import datetime as _dt
import io

from PIL import ImageGrab
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from theme import ui_font
from win_utils import is_window_visible, log, pictures_dir, window_rect


def _pil_to_pixmap(img) -> QPixmap:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG")
    pm = QPixmap()
    pm.loadFromData(buf.getvalue(), "PNG")
    return pm


def grab_virtual_screen() -> QPixmap:
    """Grab every monitor (physical pixels)."""
    try:
        return _pil_to_pixmap(ImageGrab.grab(all_screens=True))
    except Exception as e:
        log(f"virtual grab failed: {e!r}")
        return QPixmap()


def grab_primary_screen() -> QPixmap:
    try:
        return _pil_to_pixmap(ImageGrab.grab())
    except Exception as e:
        log(f"primary grab failed: {e!r}")
        return QPixmap()


def grab_window(hwnd: int) -> QPixmap:
    """Grab the given top-level window by its DWM frame bounds."""
    try:
        if not hwnd or not is_window_visible(hwnd):
            return QPixmap()
        rect = window_rect(hwnd)
        if rect is None:
            return QPixmap()
        l, t, r, b = rect
        img = ImageGrab.grab(bbox=(l, t, r, b), all_screens=True)
        return _pil_to_pixmap(img)
    except Exception as e:
        log(f"window grab failed: {e!r}")
        return QPixmap()


def save_pixmap(pm: QPixmap) -> str:
    folder = pictures_dir() / "WinNotch"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    path = folder / f"Screenshot_{stamp}.png"
    n = 1
    while path.exists():
        path = folder / f"Screenshot_{stamp}_{n}.png"
        n += 1
    pm.save(str(path), "PNG")
    return str(path)


class RegionOverlay(QWidget):
    """Full-screen dimmed overlay to drag-select a screen region.

    Emits ``finished`` exactly once: the cropped pixmap, or a null pixmap when cancelled.
    """

    finished = Signal(QPixmap)

    def __init__(self, snapshot: QPixmap):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
                         Qt.WindowType.Tool)
        self._snap = snapshot
        self._origin = QPoint()
        self._sel = QRect()
        self._dragging = False
        self._emitted = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        virt = QGuiApplication.primaryScreen().virtualGeometry()
        self.setGeometry(virt)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    # ------------------------------------------------------------ finish
    def _finish(self, pm: QPixmap):
        if self._emitted:
            return
        self._emitted = True
        self.close()
        self.finished.emit(pm)

    def closeEvent(self, e):
        if not self._emitted:
            self._emitted = True
            self.finished.emit(QPixmap())
        super().closeEvent(e)

    # ------------------------------------------------------------ events
    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self._finish(QPixmap())
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self._finish(QPixmap())
            return
        if e.button() == Qt.MouseButton.LeftButton:
            self._origin = e.position().toPoint()
            self._sel = QRect(self._origin, self._origin)
            self._dragging = True
            self.update()

    def mouseMoveEvent(self, e):
        if self._dragging:
            cur = e.position().toPoint()
            self._sel = QRect(self._origin, cur).normalized()
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            cur = e.position().toPoint()
            self._sel = QRect(self._origin, cur).normalized()
            if self._sel.width() >= 8 and self._sel.height() >= 8:
                crop = self._crop(self._sel)
                self._finish(crop if not crop.isNull() else QPixmap())
            else:
                self._sel = QRect()
                self.update()

    def _crop(self, sel: QRect) -> QPixmap:
        sw, sh = self._snap.width(), self._snap.height()
        if sw <= 0 or sh <= 0 or self.width() <= 0 or self.height() <= 0:
            return QPixmap()
        sx = sw / self.width()
        sy = sh / self.height()
        left = int(round(sel.x() * sx))
        top = int(round(sel.y() * sy))
        right = int(round((sel.x() + sel.width()) * sx))
        bottom = int(round((sel.y() + sel.height()) * sy))
        left = max(0, min(sw - 1, left))
        top = max(0, min(sh - 1, top))
        right = max(left + 1, min(sw, right))
        bottom = max(top + 1, min(sh, bottom))
        return self._snap.copy(QRect(left, top, right - left, bottom - top))

    # ------------------------------------------------------------ paint
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        r = self.rect()
        p.drawPixmap(r, self._snap)
        p.fillRect(r, QColor(6, 6, 12, 138))
        sel = self._sel
        if not sel.isNull() and sel.width() > 1 and sel.height() > 1:
            p.save()
            p.setClipRect(sel)
            p.drawPixmap(r, self._snap)
            p.restore()
            p.setPen(QPen(QColor(255, 255, 255, 235), 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(sel.adjusted(0, 0, -1, -1))
            # accent corner marks
            p.setPen(QPen(QColor(192, 132, 252), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            L = 14
            x0, y0, x1, y1 = sel.left(), sel.top(), sel.right(), sel.bottom()
            for (cx, cy, dx, dy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
                p.drawLine(QPointF(cx, cy), QPointF(cx + dx * L, cy))
                p.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * L))
            # dimension badge
            sx = self._snap.width() / max(1, self.width())
            sy = self._snap.height() / max(1, self.height())
            label = f"{int(round(sel.width() * sx))} × {int(round(sel.height() * sy))}"
            p.setFont(self._badge_font())
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(label) + 20
            bh = 26
            bx = min(max(sel.left(), 8), self.width() - tw - 8)
            by = sel.bottom() + 10
            if by + bh > self.height() - 8:
                by = sel.top() - bh - 10
            if by < 8:
                by = sel.top() + 10
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(16, 16, 24, 236))
            p.drawRoundedRect(QRectF(bx, by, tw, bh), 8, 8)
            p.setPen(QColor(244, 244, 250))
            p.drawText(QRectF(bx, by, tw, bh), int(Qt.AlignmentFlag.AlignCenter), label)
        else:
            # hint pill
            hint = "Drag to select an area   ·   Esc to cancel"
            p.setFont(self._badge_font())
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(hint) + 34
            bx = (self.width() - tw) / 2
            by = 46
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(16, 16, 24, 232))
            p.drawRoundedRect(QRectF(bx, by, tw, 34), 17, 17)
            p.setPen(QColor(240, 240, 248))
            p.drawText(QRectF(bx, by, tw, 34), int(Qt.AlignmentFlag.AlignCenter), hint)
        p.end()

    @staticmethod
    def _badge_font():
        return ui_font(11.5, QFont.Weight.DemiBold)
