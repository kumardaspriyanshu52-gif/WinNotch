"""The floating WinNotch notch window: OpenPixel-style Liquid Glass island.

Collapsed state is a flush-to-top 248x40 capsule showing battery / clock /
media; expanding morphs it into a per-tab card (492 wide by default, 640 for
Terminal, 680 for GitHub) with an icon-only 19-tab top bar and the selected
pane underneath.  The glass is a self-rendered capture + blur of the desktop
behind the notch (see glass.py).
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import (
    Property, QEasingCurve, QEvent, QLocale, QPoint, QPointF, QPropertyAnimation, QRect, QRectF,
    Qt, QTime, QTimer,
)
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap, QRegion,
)
from PySide6.QtWidgets import QApplication, QStackedWidget, QWidget

import capture
import win_utils
from glass import GlassBackdrop
from media import IDLE_STATE
from pages import PAGE_SPECS, TAB_SPECS
from theme import (
    GLASS_SCRIM, GREEN, LIQUID_BORDER_STOPS, RED, liquid_border_pen, ui_font,
)
from widgets import (
    EmptyHint, TopTabBar, draw_glyph, prep_painter, rounded_pixmap,
)


class _FallbackPage(QWidget):
    """Shown if a pane fails to construct so one bad tab never breaks the app."""

    def __init__(self, ctx, parent, w: int, h: int, label: str, msg: str):
        super().__init__(parent)
        self.ctx = ctx
        self.W = int(w)
        self.H = int(h)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(self.W, self.H)
        hint = EmptyHint("bolt", f"{label} unavailable", msg or "This pane failed to start.", self)
        hint.setGeometry(0, 0, self.W, self.H)

    def on_show(self):
        pass

    def on_hide(self):
        pass


class NotchWindow(QWidget):
    def __init__(self, ctx):
        super().__init__(None)
        self.ctx = ctx
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
                            Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("WinNotch")
        self.setWindowIcon(ctx.icon)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        # geometry (OpenPixel DipMetrics)
        self.M = 26                    # shadow margin around the notch content
        self.CW, self.CH = 248, 40     # collapsed pill
        self.R_CLOSED, self.R_OPEN = 18.0, 36.0
        self.BD_W, self.BD_H = 680, 390  # fixed glass capture region (covers every tab size)

        # card size: animated between the active tab's page dimensions
        self._sw_w, self._sw_h = 492.0, 178.0
        self._target_w, self._target_h = self._sw_w, self._sw_h
        self._size_from = (self._sw_w, self._sw_h)
        self._size_to = (self._sw_w, self._sw_h)
        self._size_t = 1.0
        self._cur_w, self._cur_h = float(self.CW), float(self.CH)

        # state
        self._p = 0.0
        self._target_p = 0.0
        self._pinned = False
        self._dismissed = False
        self._leave_since = None
        self._menu_open = False
        self._drag_active = False
        self._hover_expand = bool(ctx.settings.get("hover_expand", True))
        self._hwnd = 0
        self._last_fg = 0
        self._current_tab = TAB_SPECS[0][0]
        self._page_shown = False

        self._media_state = dict(IDLE_STATE)
        self._media_base_pos = 0.0
        self._media_base_ts = 0.0
        self._dragging_seek = False
        self._preview_pos = None

        self._art_master = None
        self._art_mini = QPixmap()

        self._battery_pct = None
        self._battery_plug = False
        self._battery_tick = 0
        self._clock_text = ""
        self._eq_phase = 0.0
        self._overlay = None

        self._mic_level = 0.0
        self._mic_state = None

        # screen
        self.screen_obj = self._pick_screen(ctx.settings.get("screen", ""))
        self._apply_screen_origin()

        # frosted-glass backdrop (capture + blur of the desktop behind the panel)
        self._backdrop = GlassBackdrop()

        self._build_ui()
        self._apply_geometry()
        self._refresh_backdrop()  # clean capture: the window is not visible yet
        self._wire_status()
        self._on_second()

        # animations
        self._anim = QPropertyAnimation(self, b"expansion", self)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._on_anim_finished)

        self._size_anim = QPropertyAnimation(self, b"sizeT", self)
        self._size_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._size_anim.finished.connect(self._on_size_anim_finished)

        # timers
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._on_second)
        self._clock_timer.start()

        self._cursor_timer = QTimer(self)
        self._cursor_timer.setInterval(70)
        self._cursor_timer.timeout.connect(self._cursor_tick)
        self._cursor_timer.start()

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(120)
        self._tick_timer.timeout.connect(self._media_tick)
        self._tick_timer.start()

        # media signals
        ctx.media.stateChanged.connect(self.on_media_state)
        ctx.media.thumbnailChanged.connect(self.on_thumbnail)
        self.on_media_state(ctx.media.state())
        try:
            self.on_thumbnail(ctx.media.thumbnail())
        except Exception:
            self.on_thumbnail(b"")

        # app-wide filter so that any click inside the panel pins it open
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    # ================================================================== setup
    def _pick_screen(self, name: str):
        screens = QGuiApplication.screens()
        for s in screens:
            if s.name() == name:
                return s
        return QGuiApplication.primaryScreen()

    def _apply_screen_origin(self):
        g = self.screen_obj.geometry()
        self._cx = g.x() + g.width() // 2
        self._top = g.y()

    def _build_ui(self):
        # ---- icon-only top tab bar (OpenPixel TopTabBar)
        self.topbar = TopTabBar(TAB_SPECS, self)
        self.topbar.hide()
        self.topbar.selected.connect(self._on_tab_selected)
        self.topbar.settingsClicked.connect(self._open_menu)
        self.tabs = self.topbar

        # ---- stacked panes
        self.stack = QStackedWidget(self)
        self.stack.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        self.stack.hide()

        ctx = self.ctx
        self._pages = {}
        for key, (label, cw, ch, cls) in PAGE_SPECS.items():
            pw, ph = int(cw - 36), int(ch - 32)
            try:
                pg = cls(ctx, self.stack)
            except Exception as e:
                win_utils.log(f"pane {key!r} failed to build: {e!r}")
                pg = _FallbackPage(ctx, self.stack, pw, ph, label, f"{type(e).__name__}: {e}")
            self._pages[key] = pg
            self.stack.addWidget(pg)
        first = self._current_tab
        if first in self._pages:
            self.stack.setCurrentWidget(self._pages[first])
        self._sync_size_to_tab(first)

        # compatibility aliases used by menus / harnesses / panes
        self.page_music = self._pages.get("music")
        self.page_player = self.page_music
        if self.page_music is not None:
            self.seek = self.page_music.wave
            self.cur_lbl = self.page_music.cur_lbl
            self.tot_lbl = self.page_music.tot_lbl
            try:
                self.page_music.wave.seekRequested.connect(self._on_music_seek)
            except Exception:
                pass

    def _wire_status(self):
        ctx = self.ctx
        notif = getattr(ctx, "notifications", None)
        if notif is not None:
            try:
                notif.badge.connect(self._on_notif_badge)
                notif.changed.connect(self._on_notif_changed)
            except Exception:
                pass
            self._on_notif_changed(getattr(notif, "items", []) or [])
        mic = getattr(ctx, "mic", None)
        if mic is not None:
            try:
                mic.levelChanged.connect(self._on_mic_level)
                self._mic_level = float(getattr(mic, "level", 0.0) or 0.0)
            except Exception:
                pass
        self._refresh_mic_status()

    # ================================================================== status badges
    def _on_notif_badge(self, n):
        try:
            n = int(n or 0)
            self.topbar.set_badge("notifications", QColor(RED) if n > 0 else None)
        except Exception:
            pass

    def _on_notif_changed(self, items):
        self._on_notif_badge(len(items or []))

    def _on_mic_level(self, level):
        try:
            self._mic_level = max(0.0, float(level))
        except Exception:
            self._mic_level = 0.0
        self._refresh_mic_status()

    def _refresh_mic_status(self):
        try:
            muted = bool(getattr(self.ctx, "mic_muted", False))
            if muted:
                state = (RED, "Muted")
            elif self._mic_level > 0.08:
                state = (GREEN, "Mic")
            else:
                state = None
            if state == self._mic_state:
                return
            self._mic_state = state
            if state is None:
                self.topbar.set_mic_status(None)
            else:
                self.topbar.set_mic_status(QColor(state[0]), state[1])
        except Exception:
            pass

    # ================================================================== expansion / size properties
    def _get_expansion(self):
        return self._p

    def _set_expansion(self, v):
        v = max(0.0, min(1.0, float(v)))
        if abs(v - self._p) < 1e-6:
            return
        self._p = v
        self._apply_geometry()
        self.update()

    expansion = Property(float, _get_expansion, _set_expansion)

    def _get_size_t(self):
        return self._size_t

    def _set_size_t(self, v):
        self._size_t = max(0.0, min(1.0, float(v)))
        if hasattr(self, "_size_from"):
            if self._size_t >= 1.0:
                # Snap exactly to the target as soon as the curve reaches 1.0
                # (don't wait for the queued `finished` callback).
                self._sw_w, self._sw_h = float(self._target_w), float(self._target_h)
            else:
                w = self._size_from[0] + (self._size_to[0] - self._size_from[0]) * self._size_t
                h = self._size_from[1] + (self._size_to[1] - self._size_from[1]) * self._size_t
                self._sw_w, self._sw_h = float(w), float(h)
            self._apply_geometry()
            self.update()

    sizeT = Property(float, _get_size_t, _set_size_t)

    def _notch_path(self, rect: QRectF, radius: float) -> QPainterPath:
        r = max(0.0, min(radius, rect.width() / 2.0, rect.height()))
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        path = QPainterPath()
        path.moveTo(x, y)
        path.lineTo(x + w, y)
        path.lineTo(x + w, y + h - r)
        path.quadTo(x + w, y + h, x + w - r, y + h)
        path.lineTo(x + r, y + h)
        path.quadTo(x, y + h, x, y + h - r)
        path.closeSubpath()
        return path

    def _apply_geometry(self):
        t = self._p
        w = self.CW + (self._sw_w - self.CW) * t
        h = self.CH + (self._sw_h - self.CH) * t
        self._cur_w, self._cur_h = float(w), float(h)
        ww = int(round(w + 2 * self.M))
        wh = int(round(h + 2 * self.M))
        x = int(round(self._cx - ww / 2.0))
        y = int(round(self._top - self.M))
        self.setGeometry(x, y, ww, wh)
        if not hasattr(self, "topbar"):
            return
        cw = max(1, int(round(w)))
        ch = max(1, int(round(h)))
        self.topbar.setGeometry(self.M, self.M, cw, 32)
        self.stack.setGeometry(self.M + 18, self.M + 32, max(1, cw - 36), max(1, ch - 32))
        show_bar = t > 0.34
        show_stack = t > 0.56
        if self.topbar.isVisibleTo(self) != show_bar:
            self.topbar.setVisible(show_bar)
        if self.stack.isVisibleTo(self) != show_stack:
            self.stack.setVisible(show_stack)

    # ================================================================== backdrop
    def _refresh_backdrop(self, masks=()):
        """Re-capture the desktop behind the panel and rebuild the blurred glass."""
        try:
            ox = int(round(self._cx - self.BD_W / 2.0))
            oy = int(round(self._top))
            self._backdrop.refresh(self.screen_obj, ox, oy, self.BD_W, self.BD_H, masks)
        except Exception as e:
            win_utils.log(f"backdrop refresh failed: {e!r}")
        self.update()

    def _open_masks(self):
        """Screen rects currently covered by WinNotch's own floating windows."""
        out = []
        try:
            out.append(QRect(self.x() - 3, self.y() - 3, self.width() + 6, self.height() + 6))
        except Exception:
            pass
        try:
            toast = self.ctx.toast
            if toast is not None and toast.isVisible():
                g = toast.geometry()
                out.append(QRect(g.x() - 3, g.y() - 3, g.width() + 6, g.height() + 6))
        except Exception:
            pass
        return out

    # ================================================================== expand / collapse
    def expand(self, pinned: bool = False, tab: str | None = None):
        if tab:
            self.select_tab(tab)
        if pinned:
            self._pinned = True
            self._dismissed = False
        if self._target_p == 1.0 and self._p > 0.999:
            return
        opening_from_closed = self._target_p <= 0.5 and self._p < 0.5
        if opening_from_closed:
            # Fresh frosted backdrop each time the notch opens; the collapsed pill
            # (and a visible toast) are patched out with the previous clean capture.
            try:
                self.ctx.toast.hide()
            except Exception:
                pass
            self._refresh_backdrop(self._open_masks())
            self._show_active_page()
        self._leave_since = None
        self._animate_to(1.0)

    def collapse(self):
        self._pinned = False
        self._dismissed = False
        self._leave_since = None
        self._preview_pos = None
        self._dragging_seek = False
        self._animate_to(0.0)

    def dismiss(self):
        """Collapse and do not re-open on hover until the cursor leaves the notch."""
        self._dismissed = True
        self.collapse()
        self._dismissed = True

    def toggle(self):
        if self._p > 0.5 or self._target_p > 0.5:
            self.collapse()
        else:
            self.expand(pinned=True)

    def _animate_to(self, target: float):
        self._anim.stop()
        self._target_p = target
        start = self._p
        dist = abs(target - start)
        if dist < 1e-4:
            self._set_expansion(target)
            self._on_anim_finished()
            return
        opening = target > start
        self._anim.setStartValue(start)
        self._anim.setEndValue(target)
        self._anim.setDuration(max(100, int((320 if opening else 230) * dist)))
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic if opening else QEasingCurve.Type.InOutCubic)
        self._anim.start()

    def _on_anim_finished(self):
        if abs(self._p - self._target_p) > 1e-3:
            return
        self._apply_geometry()
        if self._target_p <= 0.001:
            self._hide_active_page()
        self.update()

    # ------------------------------------------------------------ page lifecycle
    def _show_active_page(self):
        if self._page_shown:
            return
        pg = self._pages.get(self._current_tab)
        self._page_shown = True
        if pg is not None and hasattr(pg, "on_show"):
            try:
                pg.on_show()
            except Exception as e:
                win_utils.log(f"pane {self._current_tab!r} on_show failed: {e!r}")

    def _hide_active_page(self):
        if not self._page_shown:
            return
        self._page_shown = False
        pg = self._pages.get(self._current_tab)
        if pg is not None and hasattr(pg, "on_hide"):
            try:
                pg.on_hide()
            except Exception as e:
                win_utils.log(f"pane {self._current_tab!r} on_hide failed: {e!r}")

    def set_hover_expand(self, on: bool):
        self._hover_expand = bool(on)

    def move_to_screen(self, name: str):
        scr = self._pick_screen(name)
        was_visible = self.isVisible()
        if was_visible:
            self.hide()  # hide while grabbing the new display so the notch isn't in its own backdrop
        self.screen_obj = scr
        self._apply_screen_origin()
        self._leave_since = None
        self._apply_geometry()
        self._refresh_backdrop()
        if was_visible:
            self.show()
            self.raise_()
        self.update()

    # ================================================================== cursor / hover logic
    def _inside_content(self, gpos: QPoint) -> bool:
        lp = self.mapFromGlobal(gpos)
        return QRectF(self.M - 2, self.M - 2, self._cur_w + 4, self._cur_h + 4).contains(QPointF(lp))

    def _cursor_tick(self):
        if self._overlay is not None:
            return
        now = time.monotonic()
        try:
            hwnd = int(self.winId())
            self._hwnd = hwnd
            if hwnd and self.isVisible():
                fg = win_utils.get_foreground_window()
                if fg and fg != hwnd:
                    self._last_fg = fg
        except Exception:
            pass
        if not self.isVisible():
            return
        inside = self._inside_content(QCursor.pos())

        if self._target_p < 0.5 and self._p < 0.5:
            if not inside:
                self._dismissed = False
            elif self._hover_expand and not self._dismissed and not self._drag_active and not self._menu_open:
                self.expand(pinned=False)
            return
        if inside:
            self._leave_since = None
            # cursor came back while the panel was collapsing -> reopen (unless dismissed with Esc)
            if self._target_p < 0.5 and self._hover_expand and not self._menu_open and not self._dismissed:
                self.expand(pinned=self._pinned)
            return
        if self._target_p <= 0.01:
            return
        busy = (QApplication.mouseButtons() != Qt.MouseButton.NoButton) or \
               (QApplication.activePopupWidget() is not None) or self._drag_active or self._menu_open
        if busy:
            self._leave_since = None
            return
        if self._leave_since is None:
            self._leave_since = now
            return
        grace = 1.1 if self._pinned else 0.42
        if now - self._leave_since > grace:
            self.collapse()

    def eventFilter(self, obj, ev):
        try:
            if ev.type() == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
                pos = ev.globalPosition().toPoint()
                w = QApplication.widgetAt(pos)
                if w is not None and (w is self or self.isAncestorOf(w)):
                    self._pinned = True
                    self._leave_since = None
        except Exception:
            pass
        return super().eventFilter(obj, ev)

    def show_from_other_instance(self):
        self.show()
        self.raise_()
        self.expand(pinned=True)
        try:
            self.activateWindow()
        except Exception:
            pass

    # ================================================================== mouse / keyboard / drag-drop
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._dismissed = False
            if self._p < 0.5:
                self.expand(pinned=True)
            else:
                self._pinned = True
            self._leave_since = None
            e.accept()
            return
        super().mousePressEvent(e)

    def contextMenuEvent(self, e):
        self._open_menu()
        e.accept()

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key.Key_Escape:
            self.dismiss()
            e.accept()
            return
        if self._p > 0.5:
            st = self._media_state
            if k == Qt.Key.Key_Space and st.get("active"):
                self.ctx.media.command("toggle")
                e.accept()
                return
            if k in (Qt.Key.Key_Left, Qt.Key.Key_Right) and st.get("active") and st.get("can_seek") and st.get("duration", 0) > 0:
                delta = -5.0 if k == Qt.Key.Key_Left else 5.0
                self._seek_to(max(0.0, min(float(st["duration"]), self._current_pos() + delta)))
                e.accept()
                return
        super().keyPressEvent(e)

    def _url_paths(self, mime) -> list[str]:
        if mime is None or not mime.hasUrls():
            return []
        out = []
        for u in mime.urls():
            if u.isLocalFile():
                p = u.toLocalFile()
                if p:
                    out.append(p)
        return out

    def dragEnterEvent(self, e):
        paths = self._url_paths(e.mimeData())
        if not paths:
            e.ignore()
            return
        self._drag_active = True
        self._leave_since = None
        if self._p < 0.5:
            self.expand(pinned=True, tab="shelf")
        else:
            self.select_tab("shelf")
        e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if self._drag_active:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self._drag_active = False

    def dropEvent(self, e):
        paths = self._url_paths(e.mimeData())
        self._drag_active = False
        added = self.ctx.shelf.add_paths(paths) if paths else 0
        self._pinned = True
        self._leave_since = None
        if added:
            self.select_tab("shelf")
            self._toast_cb(f"Added {added} item{'s' if added != 1 else ''} to Shelf", "success")
        e.acceptProposedAction()

    # ================================================================== tabs / card sizing
    def _sync_size_to_tab(self, key: str):
        spec = PAGE_SPECS.get(key)
        if spec is None:
            return
        self._target_w, self._target_h = float(spec[1]), float(spec[2])
        self._sw_w, self._sw_h = float(spec[1]), float(spec[2])

    def _animate_size(self, new_w: float, new_h: float):
        new_w, new_h = float(new_w), float(new_h)
        self._target_w, self._target_h = new_w, new_h
        if abs(new_w - self._sw_w) < 0.5 and abs(new_h - self._sw_h) < 0.5:
            return
        if self._p < 0.05 or not self.isVisible():
            self._size_anim.stop()
            self._sw_w, self._sw_h = new_w, new_h
            self._apply_geometry()
            self.update()
            return
        self._size_anim.stop()
        self._size_from = (self._sw_w, self._sw_h)
        self._size_to = (new_w, new_h)
        self._size_t = 0.0
        self._size_anim.setStartValue(0.0)
        self._size_anim.setEndValue(1.0)
        self._size_anim.setDuration(280)
        self._size_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._size_anim.start()

    def _on_size_anim_finished(self):
        self._sw_w, self._sw_h = self._target_w, self._target_h
        self._size_t = 1.0
        self._apply_geometry()
        self.update()

    def select_tab(self, key: str):
        if key not in self._pages:
            return
        self.topbar.set_current(key)
        if key == self._current_tab:
            return
        old = self._pages.get(self._current_tab)
        new = self._pages.get(key)
        if self._page_shown and old is not None and hasattr(old, "on_hide"):
            try:
                old.on_hide()
            except Exception as e:
                win_utils.log(f"pane {self._current_tab!r} on_hide failed: {e!r}")
        self._current_tab = key
        if new is not None:
            self.stack.setCurrentWidget(new)
        if self._p > 0.34:
            self._page_shown = True
            if new is not None and hasattr(new, "on_show"):
                try:
                    new.on_show()
                except Exception as e:
                    win_utils.log(f"pane {key!r} on_show failed: {e!r}")
        else:
            self._page_shown = False
        spec = PAGE_SPECS.get(key)
        if spec is not None:
            self._animate_size(spec[1], spec[2])

    def _on_tab_selected(self, key: str):
        if key in self._pages:
            self.select_tab(key)

    # ================================================================== media
    def on_media_state(self, st: dict):
        st = dict(st or {})
        self._media_state = st
        self._media_base_pos = float(st.get("position", 0.0) or 0.0)
        self._media_base_ts = time.monotonic()

        active = bool(st.get("active"))
        status = st.get("status", "idle")
        playing = active and status == "playing"

        page = getattr(self, "page_music", None)
        if page is not None:
            page.set_state(st)
            try:
                page.viz.set_playing(playing)
            except Exception:
                pass
        self._update_seek_ui()
        self.update()

    def on_thumbnail(self, data: bytes):
        if data:
            pm = QPixmap()
            if not pm.loadFromData(data):
                pm = None
        else:
            pm = None
        self._art_master = pm
        if pm is not None and not pm.isNull():
            self._art_mini = rounded_pixmap(pm, 20, 20, 6)
        else:
            self._art_mini = QPixmap()
        page = getattr(self, "page_music", None)
        if page is not None:
            try:
                page.set_art(pm)
            except Exception:
                pass
        self.update()

    def _current_pos(self) -> float:
        st = self._media_state
        if not st.get("active"):
            return 0.0
        dur = float(st.get("duration", 0) or 0)
        if st.get("status") == "playing":
            pos = self._media_base_pos + max(0.0, time.monotonic() - self._media_base_ts)
        else:
            pos = self._media_base_pos
        if dur > 0:
            pos = min(pos, dur)
        return max(0.0, pos)

    def _update_seek_ui(self):
        page = getattr(self, "page_music", None)
        if page is None:
            return
        st = self._media_state
        dur = float(st.get("duration", 0) or 0)
        if self._dragging_seek and self._preview_pos is not None:
            pos = self._preview_pos
        else:
            pos = self._current_pos()
        try:
            page.set_position(pos, dur)
        except Exception:
            pass

    def _seek_to(self, pos: float):
        self._media_base_pos = float(pos)
        self._media_base_ts = time.monotonic()
        self.ctx.media.command("seek", float(pos))
        self._update_seek_ui()

    def _on_music_seek(self, pos: float):
        """MusicPage's waveform seek fired (it already sent the media command)."""
        self._media_base_pos = float(pos)
        self._media_base_ts = time.monotonic()
        self._dragging_seek = False
        self._preview_pos = None
        self._update_seek_ui()

    def _on_seek_start(self):
        self._dragging_seek = True
        self._pinned = True

    def _on_seek_preview(self, pos: float):
        self._preview_pos = float(pos)
        page = getattr(self, "page_music", None)
        if page is not None:
            try:
                page.set_position(float(pos), float(self._media_state.get("duration", 0) or 0))
            except Exception:
                pass

    def _on_seek_requested(self, pos: float):
        self._dragging_seek = False
        self._preview_pos = None
        self._seek_to(pos)

    def _on_seek_end(self):
        self._dragging_seek = False
        self._preview_pos = None

    def _media_tick(self):
        st = self._media_state
        active = bool(st.get("active"))
        if self._p > 0.5:
            self._update_seek_ui()
        elif active and st.get("status") == "playing":
            self._eq_phase += 0.5
            self.update()

    # ================================================================== clock / battery
    def _on_second(self):
        t = QTime.currentTime()
        self._clock_text = QLocale.system().toString(t, QLocale.FormatType.ShortFormat)
        self._battery_tick += 1
        if self._battery_tick % 6 == 1 or self._battery_pct is None:
            try:
                import psutil
                b = psutil.sensors_battery()
                if b is not None:
                    self._battery_pct = float(b.percent)
                    self._battery_plug = bool(b.power_plugged)
                else:
                    self._battery_pct = None
                    self._battery_plug = False
            except Exception:
                pass
        if self._p < 0.5:
            self.update()

    # ================================================================== toast / menu / screenshots
    def _ch_current(self) -> float:
        return float(self._cur_h)

    def _toast_anchor(self):
        return QPoint(int(self._cx), int(self._top + self._ch_current() + 18))

    def _toast_cb(self, text: str, kind: str = "info"):
        try:
            self.ctx.toast.show_message(text, self._toast_anchor(), kind)
        except Exception:
            pass

    def _toast_cb2(self, text: str, kind: str = "info"):
        self._toast_cb(text, kind)

    def _open_menu(self):
        self._pinned = True
        self._leave_since = None
        self._menu_open = True
        menu = None
        try:
            menu = self.ctx.build_menu(self)
            try:
                _sp, _hw, _ts, _ty, gear_x = self.topbar._metrics()
                pos = self.topbar.mapToGlobal(QPoint(int(round(gear_x)) - 4, 30))
            except Exception:
                pos = QCursor.pos()
            menu.exec(pos)
        except Exception as e:
            win_utils.log(f"menu error: {e!r}")
        finally:
            self._menu_open = False
            if menu is not None:
                menu.deleteLater()

    def start_screenshot(self, kind: str):
        self._pinned = True
        self._leave_since = None
        if kind == "region":
            self._hide_for_capture()
            QTimer.singleShot(230, self._region_grab)
        elif kind == "window":
            hwnd = self._last_fg
            if not hwnd or not win_utils.is_window_visible(hwnd):
                fg = win_utils.get_foreground_window()
                try:
                    own = int(self.winId())
                except Exception:
                    own = 0
                hwnd = fg if (fg and fg != own) else 0
            self._hide_for_capture()
            QTimer.singleShot(240, lambda: self._simple_grab("window", hwnd))
        else:
            self._hide_for_capture()
            QTimer.singleShot(240, lambda: self._simple_grab("full", 0))

    def _hide_for_capture(self):
        try:
            self.ctx.toast.hide()
        except Exception:
            pass
        self.hide()

    def _restore_after_capture(self):
        self.show()
        self.raise_()
        self._pinned = True
        self._leave_since = None
        self._apply_geometry()
        self.update()

    def _region_grab(self):
        snap = capture.grab_virtual_screen()
        if snap.isNull():
            self._restore_after_capture()
            self._toast_cb("Could not grab the screen", "warn")
            return
        overlay = capture.RegionOverlay(snap)
        self._overlay = overlay

        def done(pm):
            self._overlay = None
            if pm is None or pm.isNull():
                self._restore_after_capture()
            else:
                self._after_capture(pm, "Region captured")

        overlay.finished.connect(done)

    def _simple_grab(self, kind: str, hwnd: int):
        if kind == "window":
            pm = capture.grab_window(hwnd) if hwnd else QPixmap()
            if pm.isNull():
                self._restore_after_capture()
                self._toast_cb("No active window to capture", "warn")
                return
            label = "Window captured"
        else:
            pm = capture.grab_primary_screen()
            if pm.isNull():
                self._restore_after_capture()
                self._toast_cb("Could not grab the screen", "warn")
                return
            label = "Full screen captured"
        self._after_capture(pm, label)

    def _after_capture(self, pm: QPixmap, label: str):
        if pm is None or pm.isNull():
            self._restore_after_capture()
            return
        try:
            QApplication.clipboard().setPixmap(pm)
        except Exception:
            pass
        saved = ""
        try:
            saved = capture.save_pixmap(pm)
        except Exception as e:
            win_utils.log(f"save screenshot failed: {e!r}")
        self._restore_after_capture()
        if saved:
            self._toast_cb(f"{label} — copied & saved to Pictures\\WinNotch", "success")
        else:
            self._toast_cb(f"{label} — copied to clipboard", "success")

    # ================================================================== painting
    def paintEvent(self, e):
        p = prep_painter(self)
        t = self._p
        M = self.M
        ww, wh = self.width(), self.height()
        w, h = self._cur_w, self._cur_h
        x0, y0 = float(M), float(M)
        radius = self.R_CLOSED + (self.R_OPEN - self.R_CLOSED) * t
        rect = QRectF(x0, y0, w, h)
        path = self._notch_path(rect, radius)

        # ---- soft drop shadow (kept outside the glass panel)
        full = QPainterPath()
        full.addRect(QRectF(0, 0, ww, wh))
        p.save()
        p.setClipPath(full.subtracted(path))
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(10, 0, -1):
            grow = i * 1.8
            sp = self._notch_path(QRectF(x0 - grow, y0 - grow * 0.6 + 9, w + 2 * grow, h + grow * 1.6 + 9),
                                  radius + grow)
            p.fillPath(sp, QColor(0, 0, 0, 11 if i > 2 else 8))
        p.restore()

        # ---- Liquid Glass: blurred desktop capture clipped to the silhouette
        bd = self._backdrop
        drew = False
        try:
            drew = bd.draw(p, path, rect, float(self.x()) + M, float(self.y()) + M)
        except Exception:
            drew = False
        if not drew:
            # fallback when screen capture is unavailable: dark Liquid Glass gradient
            fg = QLinearGradient(0, y0, 0, y0 + h)
            fg.setColorAt(0.0, QColor(18, 20, 26, 228))
            fg.setColorAt(0.55, QColor(13, 14, 19, 236))
            fg.setColorAt(1.0, QColor(10, 11, 15, 244))
            p.fillPath(path, QBrush(fg))
        else:
            # adaptive legibility veil: translucent on dark content, denser on bright content
            open_a = float(bd.scrim_alpha)
            closed_a = 22.0 + (open_a - 42.0) * (136.0 / 144.0)
            closed_a = max(0.0, min(255.0, closed_a))
            a = max(0, min(255, int(round(closed_a + (open_a - closed_a) * t))))
            if a > 0:
                p.fillPath(path, QColor(GLASS_SCRIM[0], GLASS_SCRIM[1], GLASS_SCRIM[2], a))

        # ---- outer Liquid Border rim
        p.setPen(liquid_border_pen(1.05, LIQUID_BORDER_STOPS))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

        # ---- collapsed resting face
        alpha = max(0.0, 1.0 - t / 0.3)
        if alpha > 0.01:
            self._paint_collapsed(p, rect, alpha)
        p.end()

    def _paint_collapsed(self, p: QPainter, rect: QRectF, alpha: float):
        cy = rect.center().y()
        a = alpha
        pr, pg, pb = 244, 242, 238

        # ---------------- battery (left)
        bx = rect.left() + 18.0
        bw, bh = 21.0, 10.5
        p.setPen(QPen(QColor(pr, pg, pb, int(190 * a)), 1.25))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(bx, cy - bh / 2, bw, bh), 3.0, 3.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(pr, pg, pb, int(160 * a)))
        p.drawRoundedRect(QRectF(bx + bw + 1.3, cy - 2.4, 1.9, 4.8), 1.0, 1.0)

        pct = self._battery_pct
        txt = "—"
        if pct is not None:
            frac = max(0.0, min(1.0, pct / 100.0))
            fill_w = max(1.6, (bw - 4.4) * frac)
            if pct <= 20 and not self._battery_plug:
                fcol = QColor(255, 105, 97)
            elif self._battery_plug:
                fcol = QColor(GREEN)
            else:
                fcol = QColor(pr, pg, pb)
            fcol.setAlpha(int(235 * a))
            p.setBrush(fcol)
            p.drawRoundedRect(QRectF(bx + 2.2, cy - bh / 2 + 2.2, fill_w, bh - 4.4), 1.4, 1.4)
            txt = f"{int(round(pct))}%"
        f_bat = ui_font(11, QFont.Weight.DemiBold)
        p.setFont(f_bat)
        p.setPen(QColor(pr, pg, pb, int(238 * a)))
        txt_x = bx + bw + 7.0
        p.drawText(QRectF(txt_x, cy - 9, 42, 18), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), txt)
        if self._battery_plug and pct is not None:
            fm = QFontMetrics(f_bat)
            tw = fm.horizontalAdvance(txt)
            draw_glyph(p, QRectF(txt_x + tw + 2, cy - 7, 14, 14), "bolt", 9, QColor(GREEN))

        # ---------------- clock (centre)
        p.setFont(ui_font(12, QFont.Weight.DemiBold))
        p.setPen(QColor(pr, pg, pb, int(244 * a)))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), self._clock_text)

        # ---------------- media cluster (right)
        st = self._media_state
        if st.get("active"):
            rx = rect.right() - 18.0
            has_art = not self._art_mini.isNull()
            if has_art:
                p.save()
                p.setOpacity(a)
                p.drawPixmap(int(round(rx - 20)), int(round(cy - 10)), self._art_mini)
                p.restore()
                eq_right = rx - 20 - 8
            else:
                eq_right = rx
            playing = st.get("status") == "playing"
            bar_w, gap = 2.7, 2.1
            total_w = 4 * bar_w + 3 * gap
            eq_left = eq_right - total_w
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(4):
                if playing:
                    ph = self._eq_phase
                    v = 0.30 + 0.70 * abs(0.5 + 0.5 * math.sin(ph * 1.0 + i * 1.23) *
                                          math.sin(ph * 0.53 + i * 0.7 + 1.1))
                    if i == 1:
                        v = min(1.0, v * 1.15)
                    bh = 3.0 + v * 11.5
                    col = QColor(pr, pg, pb, int(245 * a))
                else:
                    bh = [4.0, 6.5, 5.0, 3.5][i]
                    col = QColor(190, 188, 182, int(170 * a))
                x = eq_left + i * (bar_w + gap)
                p.setBrush(col)
                p.drawRoundedRect(QRectF(x, cy - bh / 2.0, bar_w, bh), bar_w / 2.0, bar_w / 2.0)
