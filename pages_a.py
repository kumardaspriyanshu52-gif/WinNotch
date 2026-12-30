"""Core panes (part A): Music, Web, Notifications, Chat."""
from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QLabel, QWidget,
)

import theme
import win_utils
from pane_kit import (
    FormDialog, Pane, lbl, scroll_area, tracked_lbl,
)
from theme import (
    AMBER, DIM, GREEN, INK, MUTED, RED, TEXT, glyph, mono_font, ui_font,
)
from widgets import (
    AccentSlider, ArtWidget, EmptyHint, GlassCard, IconButton, PillButton,
    VisualizerWidget, WaveSeekSlider, draw_brand_icon, draw_glyph, elide,
    paint_card, prep_painter,
)

WHITE = QColor(244, 242, 238)
DARK = QColor(12, 12, 14)
DIM_C = QColor(162, 160, 154)
MUTED_C = QColor(206, 203, 196)


# ====================================================================== helpers
class ElideLabel(QWidget):
    """Single-line elided label that paints with exact font/colour control."""

    def __init__(self, text: str = "", font=None, color=TEXT, parent=None,
                 align=Qt.AlignmentFlag.AlignLeft):
        super().__init__(parent)
        self._text = str(text)
        self._font = font or ui_font(12)
        self._color = QColor(color)
        self._align = align
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def setText(self, text: str):
        t = str(text or "")
        if t != self._text:
            self._text = t
            self.update()

    def text(self) -> str:
        return self._text

    def set_color(self, color):
        c = QColor(color)
        if c != self._color:
            self._color = c
            self.update()

    def paintEvent(self, e):
        p = prep_painter(self)
        p.setFont(self._font)
        p.setPen(self._color)
        fm = QFontMetrics(self._font)
        txt = elide(fm, self._text, self.width())
        p.drawText(QRectF(self.rect()), int(self._align | Qt.AlignmentFlag.AlignVCenter), txt)
        p.end()


def _fmt_time(sec) -> str:
    try:
        s = max(0, int(round(float(sec or 0))))
    except Exception:
        s = 0
    return f"{s // 60}:{s % 60:02d}"


# ====================================================================== Music
class _SourceBadge(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._kind = "music"
        self.setFixedSize(24, 24)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_kind(self, kind: str):
        if kind != self._kind:
            self._kind = kind
            self.update()

    def paintEvent(self, e):
        p = prep_painter(self)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1.0))
        p.setBrush(QColor(10, 10, 12, 228))
        p.drawEllipse(QRectF(1, 1, 22, 22))
        if self._kind in ("spotify", "youtube", "ytmusic"):
            draw_brand_icon(p, 12, 12, 15, self._kind)
        else:
            draw_glyph(p, QRectF(0, 0, 24, 24), "music", 11, WHITE)
        p.end()


def _media_badge(st: dict) -> str:
    app = (str(st.get("app") or "") + " " + str(st.get("source") or "")).lower()
    if "spotify" in app:
        return "spotify"
    if "youtube music" in app or "ytmusic" in app or "music.youtube" in app:
        return "ytmusic"
    if "youtube" in app:
        return "youtube"
    if "chrome" in app or "edge" in app or "firefox" in app or "brave" in app or "opera" in app:
        return "youtube"
    return "music"


class MusicPage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=146):
        super().__init__(ctx, parent, W, H)
        self._st = {}
        self._pos = 0.0
        self._dur = 0.0
        self._loop = False

        self.art = ArtWidget(self, 74, 16)
        self.art.setGeometry(22, 0, 74, 74)
        self.badge = _SourceBadge(self)
        self.badge.setGeometry(79, 57, 24, 24)
        self.badge.raise_()

        self.title_lbl = ElideLabel("Nothing playing", ui_font(16, QFont.Weight.DemiBold), WHITE, self)
        self.title_lbl.setGeometry(112, 10, 188, 26)
        self.artist_lbl = ElideLabel("Play music or video", ui_font(13), MUTED_C, self)
        self.artist_lbl.setGeometry(112, 33, 188, 22)

        self.viz = VisualizerWidget(self, bars=24)
        self.viz.setGeometry(112, 58, 180, 24)
        self.viz.set_playing(False)
        self.viz.setVisible(False)

        self.prev_btn = IconButton("prev", 36, 16, self, tooltip="Previous")
        self.prev_btn.setGeometry(310, 20, 36, 36)
        self.prev_btn.set_active(False)
        self.play_btn = IconButton("play", 48, 20, self, style="primary", tooltip="Play / Pause")
        self.play_btn.setGeometry(350, 14, 48, 48)
        self.play_btn.set_active(False)
        self.next_btn = IconButton("next", 36, 16, self, tooltip="Next")
        self.next_btn.setGeometry(402, 20, 36, 36)
        self.next_btn.set_active(False)

        self.clock_lbl = ElideLabel("", mono_font(10.5, QFont.Weight.DemiBold), MUTED_C, self,
                                    align=Qt.AlignmentFlag.AlignRight)
        self.clock_lbl.setGeometry(W - 82, 2, 64, 16)

        self.wave = WaveSeekSlider(self, 22)
        self.wave.setGeometry(22, 92, 412, 22)
        self.wave.set_active(False)
        self.wave.seekRequested.connect(self._on_seek)
        self.wave.previewChanged.connect(self._on_preview)
        self.wave.dragEnded.connect(self._on_drag_end)

        self.cur_lbl = ElideLabel("0:00", mono_font(10.5), MUTED_C, self)
        self.cur_lbl.setGeometry(22, 105, 52, 18)
        self.tot_lbl = ElideLabel("-0:00", mono_font(10.5), MUTED_C, self,
                                  align=Qt.AlignmentFlag.AlignRight)
        self.tot_lbl.setGeometry(370, 105, 64, 18)

        self.mute_btn = IconButton("volume", 24, 13, self, tooltip="Mute")
        self.mute_btn.setGeometry(76, 102, 24, 24)
        self.vol = AccentSlider(self, maximum=100.0, value=50.0, height=18)
        self.vol.setGeometry(102, 105, 80, 18)
        self.vol.released.connect(self._on_volume_released)

        self.loop_btn = IconButton("sync", 24, 13, self, tooltip="Loop")
        self.loop_btn.setGeometry(188, 102, 24, 24)
        self.loop_btn.set_active(False)
        self.loop_btn.clicked.connect(self._toggle_loop)
        self.palette_btn = IconButton("palette", 24, 13, self, tooltip="Colour palette")
        self.palette_btn.setGeometry(216, 102, 24, 24)
        self.palette_btn.clicked.connect(lambda: self.toast("Palette follows the Liquid Glass theme", "info"))
        self.msg_btn = IconButton("message", 24, 13, self, tooltip="Lyrics")
        self.msg_btn.setGeometry(244, 102, 24, 24)
        self.msg_btn.clicked.connect(lambda: self.toast("Lyrics aren't available for this source", "info"))
        self.full_btn = IconButton("expand", 24, 13, self, tooltip="Fullscreen player")
        self.full_btn.setGeometry(272, 102, 24, 24)
        self.full_btn.clicked.connect(self._open_fullscreen)

        self.foot_lbl = ElideLabel("No active media session", ui_font(9.8), DIM_C, self)
        self.foot_lbl.setGeometry(22, H - 22, 260, 16)
        self.src_lbl = ElideLabel("SMTC", ui_font(9.8), DIM_C, self, align=Qt.AlignmentFlag.AlignRight)
        self.src_lbl.setGeometry(W - 22 - 120, H - 22, 120, 16)

        self.prev_btn.clicked.connect(lambda: self.ctx.media.command("prev"))
        self.next_btn.clicked.connect(lambda: self.ctx.media.command("next"))
        self.play_btn.clicked.connect(lambda: self.ctx.media.command("toggle"))
        self.mute_btn.clicked.connect(lambda: self.ctx.volume.toggle_mute())

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._tick_clock)
        self._clock_timer.start()
        self._tick_clock()

    # ------------------------------------------------------------ state
    def on_show(self):
        self._refresh_volume()
        self._tick_clock()

    def _refresh_volume(self):
        try:
            st = self.ctx.volume.get()
        except Exception:
            st = None
        if st:
            scalar, muted = st
            self.vol.set_value(float(scalar) * 100.0)
            self.mute_btn.set_glyph("mute" if muted else "volume")

    def _tick_clock(self):
        self.clock_lbl.setText(time.strftime("%H:%M"))

    def set_state(self, st: dict):
        if not isinstance(st, dict):
            st = {}
        self._st = dict(st)
        active = bool(st.get("active"))
        playing = active and str(st.get("status") or "") == "playing"
        if active:
            self.title_lbl.setText(str(st.get("title") or "Unknown title"))
            self.artist_lbl.setText(str(st.get("artist") or st.get("album") or ""))
            self.badge.set_kind(_media_badge(st))
            self.play_btn.set_glyph("pause" if playing else "play")
            self.play_btn.set_active(bool(st.get("can_toggle", True)))
            self.prev_btn.set_active(bool(st.get("can_prev", True)))
            self.next_btn.set_active(bool(st.get("can_next", True)))
            self.vol.set_active(True)
            app = str(st.get("app") or "").strip()
            self.foot_lbl.setText(f"{app + ' · ' if app else ''}{'Playing' if playing else 'Paused'}")
        else:
            self.title_lbl.setText("Nothing playing")
            self.artist_lbl.setText("Play music or video")
            self.badge.set_kind("music")
            self.play_btn.set_glyph("play")
            self.play_btn.set_active(False)
            self.prev_btn.set_active(False)
            self.next_btn.set_active(False)
            self.foot_lbl.setText("No active media session")
        dur = float(st.get("duration") or 0.0)
        pos = float(st.get("position") or 0.0)
        self.set_position(pos, dur)
        self.wave.set_active(active and dur > 0)
        self.wave.set_playing(playing)
        self.viz.set_playing(playing)
        self.viz.setVisible(active)
        self.src_lbl.setText(str(st.get("source") or "SMTC").upper() if active else "SMTC")

    def set_art(self, pm):
        self.art.set_pixmap(pm)

    def set_position(self, pos: float, dur: float):
        try:
            self._pos = max(0.0, float(pos or 0.0))
            self._dur = max(0.0, float(dur or 0.0))
        except Exception:
            self._pos, self._dur = 0.0, 0.0
        self.wave.set_state(self._pos, self._dur)
        if not self.wave._drag:
            self._show_times(self._pos, self._dur)
        self.wave.set_playing(self._st.get("active") and self._st.get("status") == "playing")

    def set_playing(self, on: bool):
        playing = bool(on)
        self.play_btn.set_glyph("pause" if playing else "play")
        self.wave.set_playing(playing)
        self.viz.set_playing(playing)

    def _show_times(self, pos: float, dur: float):
        self.cur_lbl.setText(_fmt_time(pos))
        self.tot_lbl.setText("-" + _fmt_time(max(0.0, dur - pos)))

    # ------------------------------------------------------------ actions
    def _on_seek(self, pos: float):
        self.ctx.media.command("seek", float(pos))
        self._pos = float(pos)
        self._show_times(self._pos, self._dur)

    def _on_preview(self, pos: float):
        if self._dur > 0:
            self._show_times(float(pos), self._dur)

    def _on_drag_end(self):
        self._show_times(self._pos, self._dur)

    def _on_volume_released(self, v: float):
        self.ctx.volume.set(max(0.0, min(1.0, float(v) / 100.0)))

    def _toggle_loop(self):
        self._loop = not self._loop
        self.loop_btn.set_active(self._loop)
        self.toast("Loop enabled" if self._loop else "Loop disabled", "info")

    def _open_fullscreen(self):
        n = getattr(self.ctx, "notch", None)
        if n is not None and hasattr(n, "select_tab"):
            n.select_tab("web")
        else:
            self.toast("Open the Web tab for YouTube", "info")


# ====================================================================== Web
_BRAND_TINTS = {
    "youtube": ("#FF0033", "#7A0018"),
    "ytmusic": ("#FF0033", "#7A0018"),
    "spotify": ("#1DB954", "#0B4F24"),
    "discord": ("#5865F2", "#2B3390"),
    "github": ("#8B949E", "#30363D"),
}
_BRAND_ICONS = ("youtube", "ytmusic", "spotify", "discord", "github")


class _SiteTile(QWidget):
    clicked = Signal()
    removeClicked = Signal()

    def __init__(self, site: dict, removable: bool, parent=None):
        super().__init__(parent)
        self.site = dict(site)
        self._removable = bool(removable)
        self._hover = False
        self._hover_x = False
        self._add = False
        self.setFixedSize(118, 46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def mark_add(self):
        self._add = True
        self._removable = False
        self.update()

    def _in_remove(self, pos) -> bool:
        return self._removable and QRectF(98, 2, 18, 18).contains(QPointF(pos))

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = self._hover_x = False
        self.update()

    def mouseMoveEvent(self, e):
        hx = self._in_remove(e.position())
        if hx != self._hover_x:
            self._hover_x = hx
            self.setCursor(Qt.CursorShape.PointingHandCursor if (hx or not self._removable) else Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            if self._in_remove(e.position()):
                self.removeClicked.emit()
            else:
                self.clicked.emit()

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = float(self.width()), float(self.height())
        r = QRectF(0.5, 0.5, w - 1, h - 1)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        if self._add:
            pen = QPen(QColor(255, 255, 255, 96 if self._hover else 64), 1.2, Qt.PenStyle.DashLine)
            pen.setDashPattern([4, 3])
            p.setPen(pen)
            p.setBrush(QColor(255, 255, 255, 18 if self._hover else 8))
            p.drawPath(path)
            p.setPen(QColor(244, 242, 238, 235 if self._hover else 190))
            p.setFont(ui_font(18, QFont.Weight.Medium))
            p.drawText(QRectF(0, 0, w, h * 0.62), int(Qt.AlignmentFlag.AlignCenter), "+")
            p.setFont(ui_font(10.5, QFont.Weight.DemiBold))
            p.drawText(QRectF(0, h * 0.52, w, h * 0.4), int(Qt.AlignmentFlag.AlignCenter), "Add site")
            p.end()
            return
        icon = str(self.site.get("icon") or "custom")
        t1, t2 = _BRAND_TINTS.get(icon, ("#5A6475", "#23262E"))
        grad = QLinearGradient(0, 0, w, h)
        c1 = QColor(t1)
        c1.setAlpha(118 if self._hover else 86)
        c2 = QColor(t2)
        c2.setAlpha(120 if self._hover else 92)
        grad.setColorAt(0.0, c1)
        grad.setColorAt(1.0, c2)
        p.setPen(theme.liquid_border_pen(1.0))
        p.setBrush(QBrush(grad))
        p.drawPath(path)
        # badge
        p.setPen(QPen(QColor(255, 255, 255, 44), 1.0))
        p.setBrush(QColor(10, 10, 13, 150))
        p.drawEllipse(QPointF(23, 23), 13.5, 13.5)
        if icon in _BRAND_ICONS:
            draw_brand_icon(p, 23, 23, 16, icon)
        else:
            draw_glyph(p, QRectF(12, 12, 22, 22), "globe", 12, WHITE)
        # texts
        p.setFont(ui_font(11.5, QFont.Weight.DemiBold))
        p.setPen(WHITE)
        p.drawText(QRectF(43, 6, w - 46, 16), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), str(self.site.get("title") or ""), w - 48))
        p.setFont(ui_font(9.4))
        p.setPen(QColor(244, 242, 238, 170))
        p.drawText(QRectF(43, 22, w - 46, 14), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), str(self.site.get("subtitle") or ""), w - 48))
        if self._removable and (self._hover or self._hover_x):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(12, 12, 14, 220 if self._hover_x else 170))
            p.drawEllipse(QPointF(107, 11), 8, 8)
            draw_glyph(p, QRectF(100, 4, 14, 14), "close", 7.5,
                       QColor(255, 255, 255, 255 if self._hover_x else 210))
        p.end()


class _DeckBadge(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(44, 44)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, e):
        p = prep_painter(self)
        p.setPen(QPen(QColor(255, 255, 255, 54), 1.0))
        p.setBrush(QColor(255, 255, 255, 30))
        p.drawEllipse(QRectF(1, 1, 42, 42))
        draw_glyph(p, QRectF(0, 0, 44, 44), "phone", 21, WHITE)
        p.end()


class WebPage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=216):
        super().__init__(ctx, parent, W, H)
        self._tiles = []
        self._deck_on = False

        self._main = QWidget(self)
        self._main.setGeometry(0, 0, W, H)
        self._main.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._empty_add = None

        self.hint = ElideLabel("Opens as chromeless app windows via Edge or Chrome", ui_font(10.2), DIM_C, self._main)
        self.hint.setGeometry(0, 174, 300, 18)

        self.deck_btn = PillButton("PC Deck", "ghost", self._main, height=30, font_size=11.5,
                                   icon="phone")
        self.deck_btn.move(W - self.deck_btn.width() - 2, 166)
        self.deck_btn.clicked.connect(lambda: self._show_deck(True))

        # ---- PC Deck view
        self._deck = QWidget(self)
        self._deck.setGeometry(0, 0, W, H)
        self._deck.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._deck.hide()
        cap = tracked_lbl(self._deck, "PC DECK · LOCAL WI-FI REMOTE", 8.4)
        cap.setGeometry(0, 0, 300, 16)
        title = lbl(self._deck, "Phone Deck", 16, QFont.Weight.DemiBold, TEXT)
        title.setGeometry(0, 16, 260, 24)
        self._back_btn = PillButton("Web", "ghost", self._deck, height=28, font_size=11, icon="back")
        self._back_btn.move(W - self._back_btn.width() - 2, 4)
        self._back_btn.clicked.connect(lambda: self._show_deck(False))

        self._deck_card = GlassCard(self._deck, radius=16, fill=QColor(255, 255, 255, 20))
        self._deck_card.setGeometry(0, 52, W, 86)
        badge = _DeckBadge(self._deck_card)
        badge.move(16, 21)
        self._deck_title = ElideLabel("", ui_font(14, QFont.Weight.DemiBold), WHITE, self._deck_card)
        self._deck_title.setGeometry(74, 14, 230, 20)
        self._deck_sub = ElideLabel("", ui_font(10.4), MUTED_C, self._deck_card)
        self._deck_sub.setGeometry(74, 34, 236, 32)
        self._deck_sub.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._deck_btn = PillButton("Turn on", "primary", self._deck_card, height=30, font_size=11.5)
        self._deck_btn.clicked.connect(self._deck_toggle)

        self._deck_hint = ElideLabel(
            "Open the Phone Deck tab for pairing QR, modes and connected phones.",
            ui_font(10.2), DIM_C, self._deck)
        self._deck_hint.setGeometry(0, 148, W, 18)
        self._open_panel_btn = PillButton("Open Phone Deck", "ghost", self._deck, height=30,
                                          font_size=11.5, icon="phone")
        self._open_panel_btn.move(0, 174)
        self._open_panel_btn.clicked.connect(self._goto_phone)

        phone = getattr(ctx, "phone", None)
        if phone is not None and hasattr(phone, "changed"):
            phone.changed.connect(self._sync_deck)

        self._reload()

    # ------------------------------------------------------------ tiles
    def _clear_tiles(self):
        for t in self._tiles:
            t.setParent(None)
            t.deleteLater()
        self._tiles = []

    def _reload(self):
        self._clear_tiles()
        web = getattr(self.ctx, "web", None)
        sites = []
        if web is not None:
            try:
                sites = web.sites()
            except Exception:
                sites = []
        total_slots = min(6, max(len(sites[:5]) + (1 if len(sites) < 6 else 0), len(sites[:5])))
        n_sites = min(5, len(sites)) if len(sites) >= 6 else min(len(sites), 5)
        if len(sites) == 6:
            n_sites = 6  # full grid, no add tile
            show_add = False
        else:
            n_sites = min(len(sites), 5)
            show_add = True
        idx = 0
        for i in range(n_sites):
            site = sites[i]
            tile = _SiteTile(site, removable=not str(site.get("id", "")).startswith(("ytmusic", "youtube", "spotify")),
                             parent=self._main)
            tile.setGeometry((idx % 3) * 126, (idx // 3) * 54, 118, 46)
            tile.clicked.connect(lambda s=site: self._open_site(s))
            tile.removeClicked.connect(lambda s=site: self._remove_site(s))
            tile.show()
            self._tiles.append(tile)
            idx += 1
        if show_add and idx < 6:
            add = _SiteTile({"title": "Add site"}, False, parent=self._main)
            add.mark_add()
            add.setGeometry((idx % 3) * 126, (idx // 3) * 54, 118, 46)
            add.clicked.connect(self._add_site)
            add.show()
            self._tiles.append(add)
        self._sync_deck()

    def _open_site(self, site: dict):
        web = getattr(self.ctx, "web", None)
        if web is None:
            self.toast("Web launcher unavailable", "warn")
            return
        try:
            web.open_url(str(site.get("url") or ""), app_window=True)
            self.toast(f"Opening {site.get('title', 'site')}…", "info")
        except Exception as ex:
            self.toast(f"Could not open site: {ex}", "error")

    def _remove_site(self, site: dict):
        web = getattr(self.ctx, "web", None)
        if web is None:
            return
        try:
            web.remove_site(str(site.get("id") or ""))
            self._reload()
            self.toast("Site removed", "info")
        except Exception:
            pass

    def _add_site(self):
        web = getattr(self.ctx, "web", None)
        if web is None:
            return
        dlg = FormDialog(self, "Add web app", [
            ("Title", "e.g. Gmail", "", False),
            ("URL", "https://mail.google.com", "", False),
        ], "Add")
        if dlg.exec():
            title, url = dlg.values()
            if not url.strip():
                self.toast("Enter a URL", "warn")
                return
            if web.add_site(title.strip(), url.strip()):
                self._reload()
                self.toast("Site added", "success")
            else:
                self.toast("Could not add site", "warn")

    # ------------------------------------------------------------ PC deck view
    def _show_deck(self, on: bool):
        self._deck_on = bool(on)
        if on:
            self._main.hide()
            self._deck.show()
            self._sync_deck()
        else:
            self._deck.hide()
            self._main.show()
            self._reload()

    def _sync_deck(self):
        phone = getattr(self.ctx, "phone", None)
        if phone is None:
            return
        running = bool(getattr(phone, "running", False))
        if running:
            self._deck_title.setText("Phone Deck is live")
            self._deck_sub.setText(f"Link {phone.url()}  ·  Code {phone.code}")
            self._deck_btn.set_text("Turn off")
            self._deck_btn.set_kind("danger")
        else:
            self._deck_title.setText("Remote control from your phone")
            self._deck_sub.setText("Media, trackpad, apps and volume over local Wi-Fi.")
            self._deck_btn.set_text("Turn on")
            self._deck_btn.set_kind("primary")
        b = self._deck_btn
        b.move(self._deck_card.width() - b.width() - 14,
               (self._deck_card.height() - b.height()) // 2)

    def _deck_toggle(self):
        phone = getattr(self.ctx, "phone", None)
        if phone is None:
            return
        if phone.running:
            phone.stop()
            self.toast("Phone Deck stopped", "info")
        else:
            if phone.start():
                self.toast("Phone Deck is live on your local network", "success")
            else:
                self.toast(phone.error or "Could not start Phone Deck", "error")
        self._sync_deck()

    def _goto_phone(self):
        n = getattr(self.ctx, "notch", None)
        if n is not None and hasattr(n, "select_tab"):
            n.select_tab("phone")
        else:
            self.toast("Open the Phone Deck tab", "info")

    def on_show(self):
        if self._deck_on:
            self._sync_deck()
        else:
            self._reload()


# ====================================================================== Notifications
class _NotifRow(QWidget):
    clicked = Signal(list)

    def __init__(self, item: dict, ids: list, count: int, parent=None):
        super().__init__(parent)
        self._item = dict(item)
        self._ids = list(ids)
        self._count = int(count)
        self._hover = False
        self.setFixedHeight(60)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self._ids)

    @staticmethod
    def _tint(app: str) -> QColor:
        name = (app or "?").strip() or "?"
        h = 0
        for i, ch in enumerate(name):
            h = (h * 31 + ord(ch) + i * 7) & 0xFFFF
        hue = h % 360
        return QColor.fromHsv(hue, 110, 190)

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = float(self.width()), float(self.height())
        r = QRectF(0.5, 0.5, w - 1, h - 1)
        paint_card(p, r, 15.0, QColor(255, 255, 255, 30 if self._hover else 16),
                   QColor(255, 255, 255, 44 if self._hover else 22), 1.0)
        app = str(self._item.get("app") or "Notification")
        col = self._tint(app)
        p.setPen(QPen(QColor(255, 255, 255, 46), 1.0))
        p.setBrush(col)
        p.drawEllipse(QPointF(32, 30), 18, 18)
        p.setFont(ui_font(15, QFont.Weight.DemiBold))
        p.setPen(DARK)
        p.drawText(QRectF(14, 12, 36, 36), int(Qt.AlignmentFlag.AlignCenter), app[:1].upper())
        tx = 62.0
        right_pad = 66.0
        p.setFont(ui_font(13.2, QFont.Weight.DemiBold))
        p.setPen(WHITE)
        p.drawText(QRectF(tx, 9, w - tx - right_pad, 19),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), str(self._item.get("title") or app), w - tx - right_pad))
        p.setFont(ui_font(11.6))
        p.setPen(MUTED_C)
        summary = str(self._item.get("body") or "")
        if not summary:
            summary = app
        p.drawText(QRectF(tx, 29, w - tx - right_pad, 19),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), summary.replace("\n", " "), w - tx - right_pad))
        p.setFont(ui_font(9.6))
        p.setPen(DIM_C)
        ts = self._item.get("ts") or 0
        p.drawText(QRectF(w - 64, 9, 52, 16),
                   int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                   win_utils.time_ago(float(ts)))
        if self._count > 1:
            p.setFont(mono_font(9.4, QFont.Weight.DemiBold))
            p.setPen(QColor(244, 242, 238, 200))
            p.drawText(QRectF(w - 64, 28, 52, 16),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), f"+{self._count - 1}")
        p.end()


class NotificationsPage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=230):
        super().__init__(ctx, parent, W, H)
        self._sa, self._inner, self._lay = scroll_area(self, 0, 0, W - 10, H - 38, spacing=6,
                                                       margins=(0, 0, 4, 0))
        self._empty = EmptyHint("bell", "No notifications yet",
                                "Toasts from your apps will be collected here.", self)
        self._empty.setGeometry(0, 16, W, 150)
        self._empty.hide()

        self._count_lbl = ElideLabel("", ui_font(10.4), DIM_C, self)
        self._count_lbl.setGeometry(2, H - 27, 300, 18)
        self._clear_btn = PillButton("Clear all", "ghost", self, height=26, font_size=10.6,
                                     icon="trash")
        self._clear_btn.move(W - self._clear_btn.width() - 2, H - 30)
        self._clear_btn.clicked.connect(self._clear_all)

        svc = getattr(ctx, "notifications", None)
        if svc is not None and hasattr(svc, "changed"):
            svc.changed.connect(self._on_changed)
        self._reload()

    def on_show(self):
        self._reload()

    def _on_changed(self, items):
        self._reload(items)

    def _reload(self, items=None):
        svc = getattr(self.ctx, "notifications", None)
        if items is None:
            items = list(getattr(svc, "items", []) or []) if svc is not None else []
        while self._lay.count():
            it = self._lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        groups = []
        seen = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            key = (str(it.get("app") or ""), str(it.get("title") or ""))
            if key in seen:
                g = groups[seen[key]]
                g["ids"].append(it.get("id"))
                g["count"] += 1
                continue
            seen[key] = len(groups)
            groups.append({"item": it, "ids": [it.get("id")], "count": 1})
        if not groups:
            self._sa.hide()
            self._empty.show()
            reason = ""
            available = True
            if svc is not None:
                available = bool(getattr(svc, "available", True))
                reason = str(getattr(svc, "reason", "") or "")
            if not available and reason:
                self._empty._sub = reason
                self._empty.update()
            self._count_lbl.setText("Notification access unavailable" if not available else "0 notifications")
            self._clear_btn.set_active(False)
        else:
            self._empty.hide()
            self._sa.show()
            for g in groups:
                row = _NotifRow(g["item"], g["ids"], g["count"], self._inner)
                row.clicked.connect(self._dismiss_ids)
                self._lay.addWidget(row)
            self._count_lbl.setText(f"{sum(g['count'] for g in groups)} notification" +
                                    ("s" if sum(g["count"] for g in groups) != 1 else ""))
            self._clear_btn.set_active(True)
        self._lay.addStretch(1)

    def _dismiss_ids(self, ids):
        svc = getattr(self.ctx, "notifications", None)
        if svc is None:
            return
        for nid in ids or []:
            try:
                svc.dismiss(nid)
            except Exception:
                pass

    def _clear_all(self):
        svc = getattr(self.ctx, "notifications", None)
        if svc is None:
            return
        try:
            ok = svc.clear_all()
        except Exception:
            ok = False
        if ok:
            self.toast("Notifications cleared", "success")
        else:
            reason = getattr(svc, "reason", "") or "Could not clear notifications"
            self.toast(reason, "warn")


# ====================================================================== Chat overlay
class ChatPage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=140):
        super().__init__(ctx, parent, W, H)
        self._live = bool(ctx.settings.get("chat_overlay_live", False))

        self._btn = PillButton("Start", "primary", self, height=32, font_size=12)
        self._btn.move(0, 88)
        self._btn.clicked.connect(self._toggle)
        self._helper = ElideLabel("Overlay is stopped", ui_font(11.4), DIM_C, self)
        self._helper.setGeometry(0, 88, W, 32)
        self._sync()

    def _sync(self):
        if self._live:
            self._btn.set_text("Stop")
            self._btn.set_kind("danger")
        else:
            self._btn.set_text("Start")
            self._btn.set_kind("primary")
        self._helper.setGeometry(self._btn.width() + 14, 88, self.W - self._btn.width() - 14, 32)
        self._helper.setText("Overlay is live — messages appear on the notch" if self._live
                             else "Chat overlay is stopped — start it during a stream")
        self.update()

    def _toggle(self):
        self._live = not self._live
        self.ctx.settings["chat_overlay_live"] = self._live
        try:
            self.ctx.save_settings()
        except Exception:
            pass
        self._sync()
        self.toast("Chat overlay is live" if self._live else "Chat overlay stopped",
                   "success" if self._live else "info")

    def paintEvent(self, e):
        p = prep_painter(self)
        w = float(self.width())
        r = QRectF(0.5, 2.5, w - 1, 73)
        paint_card(p, r, 16.0, QColor(255, 255, 255, 20), None, 1.0)
        col = GREEN if self._live else WHITE
        p.setPen(QPen(QColor(255, 255, 255, 48), 1.0))
        p.setBrush(QColor(255, 255, 255, 26))
        p.drawEllipse(QPointF(35, 39), 17, 17)
        draw_glyph(p, QRectF(18, 22, 34, 34), "message", 16, col)
        p.setFont(ui_font(14, QFont.Weight.DemiBold))
        p.setPen(WHITE)
        title = "Chat overlay is live." if self._live else "Chat overlay is stopped."
        p.drawText(QRectF(64, 18, w - 82, 22), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title)
        p.setFont(ui_font(10.8))
        p.setPen(MUTED_C)
        sub = ("Incoming messages from your stream chat appear over the notch."
               if self._live else "Start the overlay to show chat messages from your streams.")
        p.drawText(QRectF(64, 40, w - 82, 20), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), sub, w - 84))
        p.end()
