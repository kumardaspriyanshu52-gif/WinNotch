"""Core panes (part B): Shelf, Clipboard."""
from __future__ import annotations

import os
import re
import time

from PySide6.QtCore import QFileInfo, QMimeData, QPointF, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (
    QBrush, QColor, QDrag, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QFileIconProvider, QHBoxLayout, QScrollArea, QWidget,
)

import theme
import win_utils
from pane_kit import (
    FormDialog, Pane, clear_layout, draw_wrapped, lbl, scroll_area,
)
from theme import (
    DIM, GREEN, INK, MUTED, RED, TEXT, mono_font, ui_font,
)
from widgets import (
    EmptyHint, IconButton, PillButton, draw_glyph, elide, paint_card, prep_painter,
)
from pages_a import ElideLabel

WHITE = QColor(244, 242, 238)
DARK = QColor(12, 12, 14)
DIM_C = QColor(162, 160, 154)
MUTED_C = QColor(206, 203, 196)

_ICON_PROVIDER = None
_ICON_CACHE: dict[str, QPixmap] = {}


def _file_pixmap(path: str, size: int = 64) -> QPixmap:
    global _ICON_PROVIDER
    key = f"{path}|{size}"
    pm = _ICON_CACHE.get(key)
    if pm is not None:
        return pm
    try:
        if _ICON_PROVIDER is None:
            _ICON_PROVIDER = QFileIconProvider()
        icon = _ICON_PROVIDER.icon(QFileInfo(path))
        pm = icon.pixmap(QSize(size, size)) if not icon.isNull() else QPixmap()
    except Exception:
        pm = QPixmap()
    if len(_ICON_CACHE) > 240:
        _ICON_CACHE.clear()
    _ICON_CACHE[key] = pm
    return pm


# ====================================================================== Shelf
class _ShelfTile(QWidget):
    activated = Signal(str)
    removeRequested = Signal(str)

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self._path = path
        self._selected = False
        self._hover = False
        self._hover_x = False
        self._press = None
        self._pm = _file_pixmap(path, 64)
        self.setFixedSize(78, 104)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setToolTip(path)

    def set_selected(self, on: bool):
        on = bool(on)
        if on != self._selected:
            self._selected = on
            self.update()

    def _in_close(self, pos) -> bool:
        return (self.width() - 22) <= pos.x() <= self.width() - 2 and 4 <= pos.y() <= 24

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = self._hover_x = False
        self._press = None
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            if self._in_close(e.position()):
                self.removeRequested.emit(self._path)
                e.accept()
                return
            self._press = e.position()
            e.accept()

    def mouseMoveEvent(self, e):
        hx = self._in_close(e.position())
        if hx != self._hover_x:
            self._hover_x = hx
            self.update()
        if self._press is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            if (e.position() - self._press).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                self._start_drag()
                e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._press is not None:
            self._press = None
            if self.rect().contains(e.position().toPoint()):
                self.activated.emit(self._path)
            e.accept()

    def _start_drag(self):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(self._path)])
        mime.setText(self._path)
        drag = QDrag(self)
        drag.setMimeData(mime)
        if not self._pm.isNull():
            drag.setPixmap(self._pm.scaled(56, 56, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
        drag.exec(Qt.DropAction.CopyAction)

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = float(self.width()), float(self.height())
        r = QRectF(0.5, 0.5, w - 1, h - 1)
        fill = QColor(255, 255, 255, 44 if self._selected else (32 if self._hover else 18))
        if self._selected:
            border = QColor(255, 255, 255, 190)
        else:
            border = QColor(255, 255, 255, 42 if self._hover else 26)
        paint_card(p, r, 14.0, fill, border, 1.3 if self._selected else 1.0)
        ir = QRectF(5, 5, 68, 68)
        ipath = QPainterPath()
        ipath.addRoundedRect(ir, 12, 12)
        p.save()
        p.setClipPath(ipath)
        p.fillPath(ipath, QColor(255, 255, 255, 22))
        if not self._pm.isNull():
            pm = self._pm
            if pm.width() > 60 or pm.height() > 60:
                pm = pm.scaled(60, 60, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(int(ir.center().x() - pm.width() / 2.0),
                         int(ir.center().y() - pm.height() / 2.0), pm)
        else:
            draw_glyph(p, ir, "folder" if os.path.isdir(self._path) else "file", 28,
                       QColor(244, 242, 238, 205))
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 46), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(ipath)
        name = os.path.basename(self._path.rstrip("\\/")) or self._path
        p.setFont(ui_font(9.4, QFont.Weight.Medium))
        p.setPen(QColor(244, 242, 238, 232))
        p.drawText(QRectF(4, 77, w - 8, 22),
                   int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                   elide(QFontMetrics(p.font()), name, w - 10))
        if self._hover or self._hover_x:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(12, 12, 14, 225 if self._hover_x else 170))
            p.drawEllipse(QPointF(w - 14, 14), 8.5, 8.5)
            draw_glyph(p, QRectF(w - 22, 6, 16, 16), "close", 8,
                       QColor(255, 255, 255, 255 if self._hover_x else 210))
        p.end()


class ShelfPage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=180):
        super().__init__(ctx, parent, W, H)
        self._selected = ""
        self._tiles: list[_ShelfTile] = []
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._title = ElideLabel("Shelf", ui_font(13.5, QFont.Weight.DemiBold), WHITE, self)
        self._title.setGeometry(0, 2, 46, 22)
        self._count = ElideLabel("", ui_font(10.4), DIM_C, self)
        self._count.setGeometry(44, 3, 130, 20)

        self._trash = IconButton("trash", 26, 13, self, tooltip="Remove selected / clear shelf")
        self._trash.move(W - 26, 0)
        self._trash.clicked.connect(self._trash_clicked)
        self._send_btn = PillButton("Send to phone", "primary", self, height=26, font_size=10.8,
                                    icon="phone")
        self._send_btn.move(self._trash.x() - 6 - self._send_btn.width(), 0)
        self._send_btn.clicked.connect(self._send_to_phone)
        self._copy_btn = PillButton("Copy", "ghost", self, height=26, font_size=10.8)
        self._copy_btn.move(self._send_btn.x() - 6 - self._copy_btn.width(), 0)
        self._copy_btn.clicked.connect(self._copy_paths)

        self._empty = EmptyHint("shelf", "Drop files here", "They wait here until you need them",
                                self, dashed=True)
        self._empty.setGeometry(0, 34, W, 120)

        self._sa = QScrollArea(self)
        self._sa.setGeometry(0, 34, W, 120)
        self._sa.setFrameShape(QScrollArea.Shape.NoFrame)
        self._sa.setWidgetResizable(True)
        self._sa.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._sa.setStyleSheet("QScrollArea{background:transparent;border:none;} "
                               "QScrollArea>QWidget>QWidget{background:transparent;}")
        self._sa.viewport().setStyleSheet("background: transparent;")
        self._inner = QWidget()
        self._inner.setStyleSheet("background: transparent;")
        self._lay = QHBoxLayout(self._inner)
        self._lay.setContentsMargins(0, 0, 0, 4)
        self._lay.setSpacing(10)
        self._lay.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._sa.setWidget(self._inner)
        self._sa.hide()

        self._hint = ElideLabel("Drop files anywhere on the notch · drag items out to any app",
                                ui_font(10.0), DIM_C, self)
        self._hint.setGeometry(0, H - 22, W, 18)

        shelf = getattr(ctx, "shelf", None)
        if shelf is not None and hasattr(shelf, "changed"):
            shelf.changed.connect(self._reload)
        self._reload()

    # ------------------------------------------------------------ reload
    def on_show(self):
        self._reload()

    def _reload(self):
        shelf = getattr(self.ctx, "shelf", None)
        items = list(getattr(shelf, "items", []) or []) if shelf is not None else []
        if self._selected and self._selected not in items:
            self._selected = ""
        clear_layout(self._lay)
        self._tiles = []
        for path in items:
            tile = _ShelfTile(path, self._inner)
            tile.set_selected(path == self._selected)
            tile.activated.connect(self._tile_activated)
            tile.removeRequested.connect(self._tile_remove)
            self._lay.addWidget(tile)
            self._tiles.append(tile)
        if items:
            self._empty.hide()
            self._sa.show()
            self._count.setText(f"{len(items)} item" + ("s" if len(items) != 1 else ""))
        else:
            self._sa.hide()
            self._empty.show()
            self._count.setText("empty")
        self._copy_btn.set_active(bool(items))
        self._send_btn.set_active(True)
        self._trash.set_active(bool(items))

    def _tile_activated(self, path: str):
        self._selected = "" if self._selected == path else path
        for t in self._tiles:
            t.set_selected(t._path == self._selected)
        self.setFocus()

    def _tile_remove(self, path: str):
        shelf = getattr(self.ctx, "shelf", None)
        if shelf is None:
            return
        shelf.remove(path)
        if self._selected == path:
            self._selected = ""

    def _paths(self):
        shelf = getattr(self.ctx, "shelf", None)
        items = list(getattr(shelf, "items", []) or []) if shelf is not None else []
        if self._selected and self._selected in items:
            return [self._selected]
        return items

    def _copy_paths(self):
        paths = self._paths()
        if not paths:
            self.toast("Shelf is empty", "info")
            return
        QApplication.clipboard().setText("\n".join(paths))
        self.toast(f"Copied {len(paths)} path" + ("s" if len(paths) != 1 else ""), "success")

    def _send_to_phone(self):
        phone = getattr(self.ctx, "phone", None)
        if phone is None:
            self.toast("Phone Deck unavailable", "warn")
            return
        if not getattr(phone, "running", False):
            try:
                ok = phone.start()
            except Exception as ex:
                ok = False
                self.toast(f"Could not start Phone Deck: {ex}", "error")
                return
            if not ok:
                self.toast(getattr(phone, "error", "") or "Could not start Phone Deck", "warn")
                return
        QApplication.clipboard().setText(phone.url())
        self.toast(f"Phone Deck link copied — pairing code {phone.code}", "success")

    def _trash_clicked(self):
        shelf = getattr(self.ctx, "shelf", None)
        if shelf is None:
            return
        if self._selected:
            shelf.remove(self._selected)
            self._selected = ""
            self.toast("Removed from shelf", "info")
        else:
            shelf.clear()
            self.toast("Shelf cleared", "info")

    # ------------------------------------------------------------ keys & drops
    def keyPressEvent(self, e):
        mods = e.modifiers()
        if e.key() == Qt.Key.Key_C and (mods & Qt.KeyboardModifier.ControlModifier):
            self._copy_paths()
            e.accept()
            return
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self._selected:
            self._tile_remove(self._selected)
            self._selected = ""
            e.accept()
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e):
        self.setFocus()
        super().mousePressEvent(e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if not paths:
            return
        added = 0
        shelf = getattr(self.ctx, "shelf", None)
        if shelf is not None:
            try:
                added = shelf.add_paths(paths)
            except Exception:
                added = 0
        if added:
            self.toast(f"Added {added} item" + ("s" if added != 1 else "") + " to Shelf", "success")
        e.acceptProposedAction()


# ====================================================================== Clipboard
_CARD_COLORS = {
    "text": "#242428",
    "link": "#2A688A",
    "image": "#2E8B4E",
    "hex": "#9E2A4B",
    "snippet": "#1C6B58",
}
_KIND_LABEL = {"text": ("TEXT", "file"), "link": ("LINK", "link"), "image": ("IMAGE", "image"),
               "hex": ("HEX", "palette"), "snippet": ("SNIPPET", "quote")}


def _classify(text: str) -> str:
    t = (text or "").strip()
    if re.fullmatch(r"#?(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})", t) and t.startswith("#"):
        return "hex"
    if re.fullmatch(r"https?://\S+", t):
        return "link"
    return "text"


def _entry_color(kind: str) -> QColor:
    return QColor(_CARD_COLORS.get(kind, "#242428"))


class _ClipCard(QWidget):
    clicked = Signal()
    pinClicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._e = None
        self._hover = False
        self._pressed = False
        self.setFixedSize(146, 142)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_entry(self, entry: dict):
        self._e = entry
        self.setToolTip("")
        if entry.get("source") == "clip" and entry.get("kind") == "image":
            self.setToolTip("Copy image to clipboard")
        elif entry.get("source") == "snippet":
            self.setToolTip("Click to copy snippet · pin icon to pin")
        else:
            self.setToolTip("Click to copy · pin icon to pin")
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = self._pressed = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._pressed:
            self._pressed = False
            self.update()
            if not self.rect().contains(e.position().toPoint()):
                return
            if e.position().x() >= self.width() - 30 and e.position().y() <= 28:
                self.pinClicked.emit()
            else:
                self.clicked.emit()

    def paintEvent(self, e):
        p = prep_painter(self)
        k = float(self.width()), float(self.height())
        w, h = k
        r = QRectF(0.5, 0.5, w - 1, h - 1)
        e_ = self._e or {}
        kind = str(e_.get("kind") or "text")
        pinned = bool(e_.get("pinned"))
        path = QPainterPath()
        path.addRoundedRect(r, 15, 15)
        p.fillPath(path, QColor(255, 255, 255, 34 if self._hover else 18))
        # header strip
        p.save()
        p.setClipPath(path)
        col = _entry_color(kind)
        col.setAlpha(255 if (self._hover or self._pressed) else 232)
        p.fillRect(QRectF(0, 0, w, 28), col)
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 120 if self._hover else 70), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        label, ico = _KIND_LABEL.get(kind, ("TEXT", "file"))
        if pinned:
            label += " · PINNED"
        draw_glyph(p, QRectF(8, 7, 16, 16), ico, 10.5, QColor(255, 255, 255, 235))
        p.setFont(ui_font(8.0, QFont.Weight.DemiBold))
        f = p.font()
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 242))
        p.drawText(QRectF(25, 0, w - 55, 28), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(f), label, w - 56))
        pin_col = QColor(255, 255, 255, 250 if pinned else 145)
        draw_glyph(p, QRectF(w - 25, 6, 16, 16), "pin_fill" if pinned else "pin", 10.5, pin_col)
        # body
        tx = str(e_.get("text") or "")
        item = e_.get("item") or {}
        if kind == "image":
            pm = item.get("thumb")
            if not isinstance(pm, QPixmap):
                pm = QPixmap()
                if item.get("png"):
                    pm.loadFromData(item.get("png"))
            area = QRectF(10, 36, w - 20, 66)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 16))
            p.drawRoundedRect(area, 9, 9)
            if not pm.isNull():
                sc = pm.scaled(int(area.width() - 8), int(area.height() - 8),
                               Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                p.drawPixmap(int(area.center().x() - sc.width() / 2.0),
                             int(area.center().y() - sc.height() / 2.0), sc)
            else:
                draw_glyph(p, area, "image", 24, QColor(244, 242, 238, 190))
            footer = f"{item.get('w', 0)}×{item.get('h', 0)} · {win_utils.time_ago(float(e_.get('ts') or 0))}"
        elif kind == "hex":
            sw = QRectF(10, 40, 34, 34)
            c = QColor(tx.strip())
            p.setPen(QPen(QColor(255, 255, 255, 90), 1.0))
            p.setBrush(c if c.isValid() else QColor(60, 60, 64))
            p.drawRoundedRect(sw, 8, 8)
            p.setFont(mono_font(10.2, QFont.Weight.DemiBold))
            p.setPen(QColor(244, 242, 238))
            p.drawText(QRectF(50, 40, w - 58, 34), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       elide(QFontMetrics(p.font()), tx, w - 60))
            footer = f"colour · {win_utils.time_ago(float(e_.get('ts') or 0))}"
        else:
            draw_wrapped(p, QRectF(10, 35, w - 20, 76), tx, ui_font(10.6),
                         QColor(232, 229, 223), max_lines=4)
            if kind == "snippet":
                footer = f"Snippet · {len(tx)} chars"
            else:
                footer = f"{len(tx)} chars · {win_utils.time_ago(float(e_.get('ts') or 0))}"
        p.setFont(ui_font(8.8))
        p.setPen(QColor(162, 160, 154))
        p.drawText(QRectF(10, h - 22, w - 20, 16), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), footer, w - 22))
        p.end()


class _ClipRow(QWidget):
    """Compact list row."""

    clicked = Signal()

    def __init__(self, entry: dict, parent=None):
        super().__init__(parent)
        self._e = entry
        self._hover = False
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setToolTip(str(entry.get("text") or "Image clip")[:300])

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
        paint_card(p, QRectF(0.5, 0.5, w - 1, h - 1), 11.0,
                   QColor(255, 255, 255, 30 if self._hover else 14),
                   QColor(255, 255, 255, 40 if self._hover else 20), 1.0)
        kind = str(self._e.get("kind") or "text")
        col = _entry_color(kind)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1.0))
        p.setBrush(col)
        p.drawEllipse(QPointF(13, h / 2.0), 4.5, 4.5)
        label, _ico = _KIND_LABEL.get(kind, ("TEXT", "file"))
        if self._e.get("pinned"):
            label = "★ " + label
        p.setFont(ui_font(8.0, QFont.Weight.DemiBold))
        p.setPen(QColor(206, 203, 196))
        p.drawText(QRectF(24, 0, 62, h), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), label, 60))
        preview = str(self._e.get("text") or "").replace("\n", " ")
        if kind == "image":
            it = self._e.get("item") or {}
            preview = f"Image {it.get('w', 0)}×{it.get('h', 0)}"
        p.setFont(ui_font(11.0))
        p.setPen(QColor(244, 242, 238, 232))
        p.drawText(QRectF(88, 0, w - 88 - 58, h), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), preview, w - 88 - 58))
        p.setFont(ui_font(8.8))
        p.setPen(QColor(162, 160, 154))
        p.drawText(QRectF(w - 62, 0, 54, h), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                   win_utils.time_ago(float(self._e.get("ts") or 0)))
        p.end()


class ClipboardPage(Pane):
    CARD_W = 146
    CARD_H = 142

    def __init__(self, ctx, parent=None, W=456, H=196):
        super().__init__(ctx, parent, W, H)
        self._filter = "all"
        self._compact = False
        self._page = 0
        self._entries: list[dict] = []
        self._cards: list[_ClipCard] = []

        # filter chips
        self._chips: dict[str, PillButton] = {}
        x = 0
        for key, text in (("all", "All"), ("text", "Text"), ("image", "Images"), ("snippet", "Snippets")):
            c = PillButton(text, "ghost", self, height=25, font_size=10.6, pad=18)
            c.move(x, 0)
            c.clicked.connect(lambda k=key: self._set_filter(k))
            c.show()
            self._chips[key] = c
            x += c.width() + 6

        self._grid_btn = IconButton("list2", 25, 12, self, style="glass", tooltip="Compact list")
        self._grid_btn.move(W - 25, 0)
        self._grid_btn.clicked.connect(self._toggle_compact)
        self._clear_btn = PillButton("Clear", "ghost", self, height=25, font_size=10.6, pad=18)
        self._clear_btn.move(W - 25 - 6 - self._clear_btn.width(), 0)
        self._clear_btn.clicked.connect(self._clear)
        self._new_btn = PillButton("New", "primary", self, height=25, font_size=10.6, pad=20)
        self._new_btn.move(self._clear_btn.x() - 6 - self._new_btn.width(), 0)
        self._new_btn.clicked.connect(self._new_snippet)
        self._new_btn.hide()

        self._empty = EmptyHint("copy", "Nothing here yet",
                                "Copy text or images and they'll appear here.", self)
        self._empty.setGeometry(0, 28, W, 140)

        # compact list
        self._csa, self._cinner, self._clay = scroll_area(self, 0, 34, W - 6, H - 38, spacing=4,
                                                          margins=(0, 0, 4, 0))
        self._csa.hide()

        self._prev = IconButton("chevron_left", 26, 13, self, style="glass")
        self._prev.move(4, 92)
        self._prev.clicked.connect(lambda: self._page_by(-1))
        self._next = IconButton("chevron_right", 26, 13, self, style="glass")
        self._next.move(W - 30, 92)
        self._next.clicked.connect(lambda: self._page_by(1))
        self._prev.hide()
        self._next.hide()

        model = getattr(ctx, "clip_model", None)
        if model is not None and hasattr(model, "changed"):
            model.changed.connect(self._reload)
        self._reload()

    # ------------------------------------------------------------ entries
    def _build_entries(self) -> list[dict]:
        settings = self.ctx.settings
        raw_snips = settings.get("snippets")
        snippets = raw_snips if isinstance(raw_snips, list) else []
        raw_pins = settings.get("clipboard_pins")
        pins = set(raw_pins) if isinstance(raw_pins, list) else set()
        snips = []
        for s in snippets:
            if not isinstance(s, dict):
                continue
            txt = str(s.get("text") or "")
            if not txt.strip():
                continue
            snips.append({"source": "snippet", "kind": "snippet", "pinned": bool(s.get("pinned")),
                          "ts": float(s.get("ts") or 0), "text": txt, "snip": s})
        clips = []
        model = getattr(self.ctx, "clip_model", None)
        items = list(getattr(model, "items", []) or []) if model is not None else []
        for i, it in enumerate(items):
            if not isinstance(it, dict):
                continue
            h = it.get("hash")
            ts = float(it.get("ts") or 0)
            if it.get("kind") == "image":
                clips.append({"source": "clip", "kind": "image", "pinned": h in pins, "ts": ts,
                              "text": "", "item": it, "index": i})
            else:
                txt = str(it.get("text") or "")
                clips.append({"source": "clip", "kind": _classify(txt), "pinned": h in pins,
                              "ts": ts, "text": txt, "item": it, "index": i})
        f = self._filter
        if f == "snippet":
            out = snips
        elif f == "image":
            out = [c for c in clips if c["kind"] == "image"]
        elif f == "text":
            out = [c for c in clips if c["kind"] != "image"]
        else:
            out = snips + clips
        out = sorted(out, key=lambda e: (0 if e["pinned"] else 1, -e["ts"]))
        return out

    # ------------------------------------------------------------ reload
    def _reload(self):
        self._entries = self._build_entries()
        max_page = max(0, (len(self._entries) - 1) // 3)
        self._page = max(0, min(self._page, max_page))
        for key, chip in self._chips.items():
            chip.set_kind("primary" if key == self._filter else "ghost")
            chip.update()
        self._new_btn.setVisible(self._filter == "snippet")
        for c in self._cards:
            c.setParent(None)
            c.deleteLater()
        self._cards = []

        has = bool(self._entries)
        if not has:
            self._empty.show()
            self._csa.hide()
            self._prev.hide()
            self._next.hide()
            self._clear_btn.set_active(False)
            self.update()
            return
        self._empty.hide()
        self._clear_btn.set_active(True)
        if self._compact:
            self._sa_hide_cards()
            self._reload_compact()
            self.update()
            return
        self._csa.hide()
        start = self._page * 3
        for i, entry in enumerate(self._entries[start:start + 3]):
            card = _ClipCard(self)
            card.set_entry(entry)
            card.move(i * 155, 34)
            card.clicked.connect(lambda e=entry: self._copy_entry(e))
            card.pinClicked.connect(lambda e=entry: self._toggle_pin(e))
            card.show()
            self._cards.append(card)
        many = len(self._entries) > 3
        self._prev.setVisible(many)
        self._next.setVisible(many)
        if many:
            self._prev.set_active(self._page > 0)
            self._next.set_active(self._page < max_page)
        self.update()

    def _sa_hide_cards(self):
        for c in self._cards:
            c.hide()
        self._prev.hide()
        self._next.hide()

    def _reload_compact(self):
        clear_layout(self._clay)
        self._csa.show()
        for entry in self._entries:
            row = _ClipRow(entry, self._cinner)
            row.clicked.connect(lambda e=entry: self._copy_entry(e))
            self._clay.addWidget(row)
        self._clay.addStretch(1)

    # ------------------------------------------------------------ interactions
    def _set_filter(self, key: str):
        if key == self._filter:
            return
        self._filter = key
        self._page = 0
        self._reload()

    def _toggle_compact(self):
        self._compact = not self._compact
        self._grid_btn.set_glyph("grid" if self._compact else "list2")
        self._grid_btn.setToolTip("Card view" if self._compact else "Compact list")
        if not self._compact:
            self._csa.hide()
        self._reload()

    def _page_by(self, delta: int):
        max_page = max(0, (len(self._entries) - 1) // 3)
        np = max(0, min(max_page, self._page + delta))
        if np != self._page:
            self._page = np
            self._reload()

    def _copy_entry(self, entry: dict):
        if entry.get("source") == "snippet":
            QApplication.clipboard().setText(str(entry.get("text") or ""))
            self.toast("Snippet copied", "success")
            return
        model = getattr(self.ctx, "clip_model", None)
        if model is None:
            return
        h = (entry.get("item") or {}).get("hash")
        idx = -1
        for i, it in enumerate(getattr(model, "items", []) or []):
            if isinstance(it, dict) and it.get("hash") == h:
                idx = i
                break
        if idx < 0:
            self._reload()
            return
        if model.copy_item(idx):
            self.toast("Copied to clipboard", "success")
        else:
            self.toast("Could not copy this clip", "warn")

    def _toggle_pin(self, entry: dict):
        settings = self.ctx.settings
        if entry.get("source") == "snippet":
            sid = (entry.get("snip") or {}).get("id")
            raw = settings.get("snippets")
            if not isinstance(raw, list):
                raw = []
            for s in raw:
                if isinstance(s, dict) and s.get("id") == sid:
                    s["pinned"] = not bool(s.get("pinned"))
                    break
            settings["snippets"] = raw
        else:
            h = (entry.get("item") or {}).get("hash")
            raw = settings.get("clipboard_pins")
            pins = list(raw) if isinstance(raw, list) else []
            if h in pins:
                pins = [p for p in pins if p != h]
            else:
                pins.append(h)
            settings["clipboard_pins"] = pins
        try:
            self.ctx.save_settings()
        except Exception:
            pass
        self.toast("Unpinned" if entry.get("pinned") else "Pinned", "info")
        self._reload()

    def _clear(self):
        if self._filter == "snippet":
            self.ctx.settings["snippets"] = []
            try:
                self.ctx.save_settings()
            except Exception:
                pass
            self.toast("Snippets cleared", "info")
            self._reload()
            return
        model = getattr(self.ctx, "clip_model", None)
        if model is not None:
            model.clear()
        self.toast("Clipboard history cleared", "info")

    def _new_snippet(self):
        dlg = FormDialog(self, "New snippet", [
            ("Snippet text", "Paste or type a reusable snippet", "", False),
        ], "Save")
        if not dlg.exec():
            return
        text = (dlg.values()[0] or "").strip()
        if not text:
            self.toast("Snippet is empty", "warn")
            return
        raw = self.ctx.settings.get("snippets")
        snippets = raw if isinstance(raw, list) else []
        snippets.append({"id": f"sn-{int(time.time() * 1000)}", "text": text,
                         "ts": time.time(), "pinned": False})
        self.ctx.settings["snippets"] = snippets
        try:
            self.ctx.save_settings()
        except Exception:
            pass
        self._page = 0
        self._reload()
        self.toast("Snippet saved", "success")

    def on_show(self):
        self._reload()

    def paintEvent(self, e):
        if self._compact or not self._entries:
            return
        n_pages = (len(self._entries) + 2) // 3
        if n_pages <= 1:
            return
        p = prep_painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        spacing = 11.0
        total = (n_pages - 1) * spacing
        x0 = self.width() / 2.0 - total / 2.0
        cy = self.height() - 10.0
        for i in range(n_pages):
            p.setBrush(QColor(244, 242, 238, 225 if i == self._page else 70))
            p.drawEllipse(QPointF(x0 + i * spacing, cy), 2.5, 2.5)
        p.end()
