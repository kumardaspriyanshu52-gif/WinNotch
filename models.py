"""Small clipboard-history and file-shelf models for WinNotch."""
from __future__ import annotations

import hashlib
import os
import time

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QTimer, Qt, Signal
from PySide6.QtGui import QImage

MAX_CLIPS = 25
MAX_SHELF = 24
MAX_TEXT = 200_000


class ClipboardModel(QObject):
    """Watches the system clipboard and keeps the most recent text/image clips."""

    changed = Signal()

    def __init__(self, clipboard, parent=None):
        super().__init__(parent)
        self.clipboard = clipboard
        self.items = []
        self._ignore_until = 0.0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._capture)
        self.clipboard.dataChanged.connect(self._on_changed)

    def _on_changed(self):
        self._timer.start()

    def _capture(self):
        if time.monotonic() < self._ignore_until:
            return
        cb = self.clipboard
        try:
            md = cb.mimeData()
        except Exception:
            return
        if md is None:
            return
        item = None
        try:
            text = cb.text() if md.hasText() else ""
            if text and text.strip():
                if len(text) > MAX_TEXT:
                    text = text[:MAX_TEXT]
                item = {
                    "kind": "text",
                    "text": text,
                    "hash": hashlib.md5(text.encode("utf-8", "ignore")).hexdigest(),
                    "ts": time.time(),
                }
            elif md.hasImage():
                img = cb.image()
                if not img.isNull() and img.width() > 0 and img.height() > 0:
                    ba = QByteArray()
                    buf = QBuffer(ba)
                    buf.open(QIODevice.OpenModeFlag.WriteOnly)
                    img.save(buf, "PNG")
                    buf.close()
                    data = bytes(ba)
                    if data:
                        thumb = img
                        if max(img.width(), img.height()) > 420:
                            thumb = img.scaledToWidth(360, Qt.TransformationMode.SmoothTransformation)
                        item = {
                            "kind": "image",
                            "text": "",
                            "png": data,
                            "thumb": thumb,
                            "w": img.width(),
                            "h": img.height(),
                            "hash": hashlib.md5(data).hexdigest(),
                            "ts": time.time(),
                        }
        except Exception:
            item = None
        if item is None:
            return
        for i, old in enumerate(self.items):
            if old["hash"] == item["hash"] and old["kind"] == item["kind"]:
                self.items.pop(i)
                break
        self.items.insert(0, item)
        del self.items[MAX_CLIPS:]
        self.changed.emit()

    def copy_item(self, index: int) -> bool:
        if not (0 <= index < len(self.items)):
            return False
        item = self.items[index]
        self._ignore_until = time.monotonic() + 0.35
        try:
            if item["kind"] == "text":
                self.clipboard.setText(item["text"])
            else:
                img = QImage.fromData(item["png"], "PNG")
                if img.isNull():
                    return False
                self.clipboard.setImage(img)
        except Exception:
            return False
        # bump to the top
        if index != 0:
            self.items.pop(index)
            item = dict(item)
            item["ts"] = time.time()
            self.items.insert(0, item)
            self.changed.emit()
        return True

    def clear(self):
        if self.items:
            self.items.clear()
            self.changed.emit()


class ShelfModel(QObject):
    """A temporary file shelf (paths only; files stay where they are)."""

    changed = Signal()

    def __init__(self, settings: dict, save_cb, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.save_cb = save_cb
        raw = settings.get("shelf", [])
        self.items = [p for p in raw if isinstance(p, str)][:MAX_SHELF] if isinstance(raw, list) else []

    def _key(self, path: str) -> str:
        return os.path.normcase(os.path.normpath(path))

    def add_paths(self, paths) -> int:
        added = 0
        keys = {self._key(p) for p in self.items}
        for p in paths:
            if not p:
                continue
            p = os.path.normpath(p)
            if not os.path.exists(p):
                continue
            k = self._key(p)
            if k in keys:
                self.items = [x for x in self.items if self._key(x) != k]
            self.items.insert(0, p)
            keys.add(k)
            added += 1
        if added:
            del self.items[MAX_SHELF:]
            self._persist()
            self.changed.emit()
        return added

    def remove(self, path: str):
        k = self._key(path)
        new = [x for x in self.items if self._key(x) != k]
        if len(new) != len(self.items):
            self.items = new
            self._persist()
            self.changed.emit()

    def clear(self):
        if self.items:
            self.items = []
            self._persist()
            self.changed.emit()

    def _persist(self):
        self.settings["shelf"] = list(self.items)
        try:
            self.save_cb()
        except Exception:
            pass
