"""Core panes (part E): Calls, Phone Deck."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor, QDesktopServices, QFont, QFontMetrics, QImage, QPainterPath, QPen, QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QLabel, QVBoxLayout, QWidget,
)

import services
from pane_kit import FormDialog, Pane, Ring, lbl, tracked_lbl
from pages_a import ElideLabel
from theme import (
    AMBER, DIM, GREEN, INK, MUTED, RED, TEXT, mono_font, ui_font,
)
from widgets import (
    AccentSlider, GlassCard, IconButton, PillButton, draw_glyph, elide,
    paint_card, prep_painter,
)

WHITE = QColor(244, 242, 238)
DARK = QColor(12, 12, 14)
DIM_C = QColor(162, 160, 154)
MUTED_C = QColor(206, 203, 196)
MINT = QColor(118, 255, 156)
_CALL_ROWS = []


# ====================================================================== Calls
class _MicRing(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._level = 0.0
        self._muted = False
        self._elapsed = 0.0
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setToolTip("Click to mute or unmute the microphone")

    def set_level(self, v: float):
        v = max(0.0, min(1.0, float(v)))
        if abs(v - self._level) > 0.003:
            self._level = v
            self.update()

    def set_muted(self, on: bool):
        on = bool(on)
        if on != self._muted:
            self._muted = on
            self.update()

    def set_elapsed(self, sec: float):
        self._elapsed = float(sec)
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

    def _color(self) -> QColor:
        if self._muted:
            return QColor(255, 69, 58)
        t = max(0.0, min(1.0, self._level))
        return QColor(int(48 + (118 - 48) * t), int(209 + (255 - 209) * t), int(88 + (156 - 88) * t))

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = float(self.width()), float(self.height())
        cx, cy = w / 2.0, 56.0
        col = self._color()
        lvl = 0.0 if self._muted else max(0.0, min(1.0, self._level))
        glow_r = 42.0 + 7.0 * lvl + (2.0 if self._hover else 0.0)
        grad = QRadialGradient(QPointF(cx, cy), glow_r)
        c0 = QColor(col)
        c0.setAlpha(84 if not self._muted else 60)
        c1 = QColor(col)
        c1.setAlpha(0)
        grad.setColorAt(0.0, c0)
        grad.setColorAt(1.0, c1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawEllipse(QPointF(cx, cy), glow_r, glow_r)
        p.setBrush(QColor(255, 255, 255, 26 if self._hover else 20))
        p.drawEllipse(QPointF(cx, cy), 39, 39)
        ring_col = QColor(col)
        ring_col.setAlpha(150 + int(80 * lvl))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ring_col, 2.2))
        p.drawEllipse(QPointF(cx, cy), 39, 39)
        # inner energy arc
        if not self._muted and lvl > 0.02:
            arc_col = QColor(MINT)
            arc_col.setAlpha(90 + int(120 * lvl))
            p.setPen(QPen(arc_col, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            span = int(-360 * 16 * min(1.0, lvl * 1.2))
            p.drawArc(QRectF(cx - 33, cy - 33, 66, 66), 90 * 16, span)
        gcol = QColor(255, 150, 142) if self._muted else QColor(255, 255, 255, 245)
        draw_glyph(p, QRectF(cx - 20, cy - 20, 40, 40), "mic", 26, gcol)
        if self._muted:
            p.setPen(QPen(QColor(255, 69, 58, 240), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(cx - 14, cy + 14), QPointF(cx + 14, cy - 14))
        # status + elapsed
        p.setFont(ui_font(13.2, QFont.Weight.DemiBold))
        p.setPen(QColor(255, 145, 136) if self._muted else WHITE)
        p.drawText(QRectF(0, 106, w, 20), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                   "Mic muted" if self._muted else "Hearing you")
        p.setFont(mono_font(10.6))
        p.setPen(DIM_C)
        sec = int(self._elapsed)
        p.drawText(QRectF(0, 126, w, 18), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                   f"{sec // 60:02d}:{sec % 60:02d}")
        p.setFont(ui_font(9.2))
        p.setPen(QColor(162, 160, 154, 190))
        p.drawText(QRectF(0, 148, w, 16), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                   "Click the mic to mute")
        p.end()


class _CallRow(QWidget):
    clicked = Signal()

    def __init__(self, glyph_key: str, title: str, subtitle: str, hint: str = "", parent=None):
        super().__init__(parent)
        self._glyph = glyph_key
        self._title = title
        self._subtitle = subtitle
        self._hint = hint
        self._hover = False
        self._level = None       # None = no bar; float = mic level bar
        self._muted = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_subtitle(self, text: str):
        self._subtitle = str(text)
        self.update()

    def set_hint(self, text: str):
        self._hint = str(text)
        self.update()

    def set_level(self, v: float, muted: bool = False):
        self._level = max(0.0, min(1.0, float(v)))
        self._muted = bool(muted)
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
        paint_card(p, QRectF(0.5, 0.5, w - 1, h - 1), 13.0,
                   QColor(255, 255, 255, 30 if self._hover else 16), None, 1.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 28))
        p.drawEllipse(QPointF(22, h / 2.0), 12, 12)
        draw_glyph(p, QRectF(10, h / 2.0 - 12, 24, 24), self._glyph, 12, WHITE)
        p.setFont(ui_font(11.8, QFont.Weight.DemiBold))
        p.setPen(WHITE)
        p.drawText(QRectF(44, 4, w - 44 - 76, 17), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), self._title, w - 44 - 76))
        p.setFont(ui_font(9.4))
        p.setPen(MUTED_C)
        if self._level is None:
            p.drawText(QRectF(44, 21, w - 44 - 76, 15), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       elide(QFontMetrics(p.font()), self._subtitle, w - 44 - 76))
        else:
            p.drawText(QRectF(44, 21, 62, 15), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       self._subtitle)
            bar = QRectF(108, 26, w - 108 - 78, 5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 34))
            p.drawRoundedRect(bar, 2.5, 2.5)
            lv = 0.0 if self._muted else self._level
            if lv > 0.01:
                p.setBrush(QColor(255, 120, 110) if self._muted else QColor(MINT))
                p.drawRoundedRect(QRectF(bar.left(), bar.top(), max(4.0, bar.width() * lv), bar.height()), 2.5, 2.5)
        p.setFont(ui_font(9.6, QFont.Weight.DemiBold))
        p.setPen(QColor(255, 145, 136) if (self._level is not None and self._muted) else QColor(244, 242, 238, 190))
        p.drawText(QRectF(w - 72, 0, 60, h), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                   self._hint)
        p.end()


class CallsPage(Pane):
    camerasChecked = Signal(list)

    def __init__(self, ctx, parent=None, W=456, H=172):
        super().__init__(ctx, parent, W, H)
        self._cameras = None       # None = not checked yet
        self._cam_checking = False
        self._started = time.monotonic()
        self._elapsed = 0.0
        self.camerasChecked.connect(self._camera_done)

        self._ring = _MicRing(self)
        self._ring.setGeometry(0, 0, 136, H)
        self._ring.clicked.connect(self._toggle_mute)

        self._head = ElideLabel("Ready for calls", ui_font(13.5, QFont.Weight.DemiBold), WHITE, self)
        self._head.setGeometry(144, 0, 200, 24)
        sub = ElideLabel("Tap a card to check your gear", ui_font(9.4), DIM_C, self,
                         align=Qt.AlignmentFlag.AlignRight)
        sub.setGeometry(W - 160, 0, 160, 24)

        self._speakers = _CallRow("volume", "Speakers Test", "Play a short test tone", "Play", self)
        self._speakers.setGeometry(144, 30, 312, 40)
        self._speakers.clicked.connect(self._test_speakers)
        self._mic_row = _CallRow("mic", "Microphone", "Live level", "Live", self)
        self._mic_row.setGeometry(144, 76, 312, 40)
        self._mic_row.clicked.connect(self._toggle_mute)
        self._camera = _CallRow("camera", "Check camera", "Find your webcam", "Check", self)
        self._camera.setGeometry(144, 122, 312, 40)
        self._camera.clicked.connect(self._check_camera)

        mic = getattr(ctx, "mic", None)
        if mic is not None and hasattr(mic, "levelChanged"):
            mic.levelChanged.connect(self._on_mic_level)
        self._muted = bool(getattr(ctx, "mic_muted", False))
        self._level = float(getattr(mic, "level", 0.0) or 0.0) if mic is not None else 0.0
        self._apply_level()

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ------------------------------------------------------------ level / mute
    def _on_mic_level(self, v: float):
        self._level = max(0.0, min(1.0, float(v)))
        self._apply_level()

    def _apply_level(self):
        muted = bool(getattr(self.ctx, "mic_muted", False))
        self._muted = muted
        self._ring.set_muted(muted)
        self._ring.set_level(self._level)
        self._mic_row.set_level(self._level, muted)
        self._mic_row.set_hint("Muted" if muted else "Live")

    def _toggle_mute(self):
        self.ctx.mic_muted = not bool(getattr(self.ctx, "mic_muted", False))
        self._apply_level()
        n = getattr(self.ctx, "notch", None)
        if n is not None and hasattr(n, "_refresh_mic_status"):
            try:
                n._refresh_mic_status()
            except Exception:
                pass
        self.toast("Microphone muted" if self.ctx.mic_muted else "Microphone live", "info")

    def sync_mute(self):
        self._apply_level()

    # ------------------------------------------------------------ checks
    def _test_speakers(self):
        try:
            ok = services.AudioTestService.play_test_tone()
        except Exception:
            ok = False
        if ok:
            self.toast("Playing a short test tone", "success")
        else:
            self.toast("Couldn't play the test tone — check your audio output", "warn")

    def _check_camera(self):
        if self._cameras is None:
            if self._cam_checking:
                return
            self._cam_checking = True
            self._camera.set_subtitle("Checking…")
            self._camera.set_hint("…")

            def work():
                try:
                    cams = services.AudioTestService.list_cameras()
                except Exception:
                    cams = []
                try:
                    self.camerasChecked.emit(list(cams or []))
                except Exception:
                    pass

            threading.Thread(target=work, name="WinNotchCameraCheck", daemon=True).start()
            return
        if self._cameras:
            try:
                QDesktopServices.openUrl(QUrl("microsoft.windows.camera:"))
                self.toast("Opening Camera", "info")
            except Exception:
                self.toast("Couldn't open the Camera app", "warn")
        else:
            self.toast("No camera detected", "warn")

    def _camera_done(self, cams):
        self._cam_checking = False
        self._cameras = list(cams or [])
        if self._cameras:
            first = self._cameras[0]
            self._camera.set_subtitle(first if len(self._cameras) == 1 else f"{len(self._cameras)} cameras · {first}")
            self._camera.set_hint("Open")
            self.toast(f"Camera detected: {first}", "success")
        else:
            self._camera.set_subtitle("No camera detected")
            self._camera.set_hint("Retry")
            self.toast("No camera detected", "warn")

    # ------------------------------------------------------------ timer
    def _tick(self):
        self._elapsed = max(0.0, time.monotonic() - self._started)
        self._ring.set_elapsed(self._elapsed)

    def on_show(self):
        self._apply_level()
        if not self._timer.isActive():
            self._timer.start()
        self._tick()

    def on_hide(self):
        self._timer.stop()
        self._elapsed = max(0.0, time.monotonic() - self._started)


# ====================================================================== Phone Deck
class _StatusDot(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._color = QColor(AMBER)
        self.setFixedSize(12, 12)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_color(self, color):
        c = QColor(color)
        if c != self._color:
            self._color = c
            self.update()

    def paintEvent(self, e):
        p = prep_painter(self)
        c = QColor(self._color)
        c.setAlpha(60)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawEllipse(QPointF(6, 6), 5.5, 5.5)
        p.setBrush(self._color)
        p.drawEllipse(QPointF(6, 6), 3.4, 3.4)
        p.end()


class _PhoneHero(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(68, 68)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, e):
        p = prep_painter(self)
        cx = cy = 34.0
        for r, a in ((32, 22), (26, 34), (21, 190)):
            p.setPen(QPen(QColor(255, 255, 255, 50 if a > 100 else 34), 1.0))
            p.setBrush(QColor(255, 255, 255, a) if a < 100 else QColor(12, 12, 14, 150))
            p.drawEllipse(QPointF(cx, cy), r, r)
        draw_glyph(p, QRectF(cx - 16, cy - 16, 32, 32), "phone", 22, WHITE)
        p.end()


class PhoneDeckPage(Pane):
    MODES = ("Music", "Trackpad", "Apps", "Volume", "PC")

    def __init__(self, ctx, parent=None, W=456, H=186):
        super().__init__(ctx, parent, W, H)
        self._mode_pills = {}

        # ---- off view
        self._off = QWidget(self)
        self._off.setGeometry(0, 0, W, H)
        self._off.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        hero = _PhoneHero(self._off)
        hero.move((W - 68) // 2, 2)
        self._off_title = ElideLabel("Your phone, as a deck for this PC",
                                     ui_font(16, QFont.Weight.DemiBold), WHITE, self._off,
                                     align=Qt.AlignmentFlag.AlignHCenter)
        self._off_title.setGeometry(0, 74, W, 24)
        self._off_sub = ElideLabel("Control media, trackpad, apps and volume over local Wi-Fi.",
                                   ui_font(10.6), MUTED_C, self._off, align=Qt.AlignmentFlag.AlignHCenter)
        self._off_sub.setGeometry(0, 98, W, 18)
        self._on_btn = PillButton("Turn on", "primary", self._off, height=32, font_size=11.8, icon="power")
        self._get_btn = PillButton("Get the app", "ghost", self._off, height=32, font_size=11.8, icon="qr")
        total = self._on_btn.width() + 10 + self._get_btn.width()
        x0 = (W - total) // 2
        self._on_btn.move(x0, 126)
        self._get_btn.move(x0 + self._on_btn.width() + 10, 126)
        self._on_btn.clicked.connect(self._turn_on)
        self._get_btn.clicked.connect(self._get_the_app)
        self._off_hint = ElideLabel("Your phone and PC need to be on the same Wi-Fi network.",
                                    ui_font(9.6), DIM_C, self._off, align=Qt.AlignmentFlag.AlignHCenter)
        self._off_hint.setGeometry(0, 164, W, 16)

        # ---- running view
        self._on = QWidget(self)
        self._on.setGeometry(0, 0, W, H)
        self._on.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._dot = _StatusDot(self._on)
        self._dot.move(0, 7)
        self._status_lbl = ElideLabel("Phone Deck · Waiting", ui_font(13.5, QFont.Weight.DemiBold), WHITE, self._on)
        self._status_lbl.setGeometry(17, 0, 190, 26)
        self._ip_lbl = ElideLabel("", mono_font(9.6), DIM_C, self._on, align=Qt.AlignmentFlag.AlignRight)
        self._ip_lbl.setGeometry(W - 214, 0, 134, 26)
        self._off_btn = PillButton("Turn off", "danger", self._on, height=26, font_size=10.6)
        self._off_btn.move(W - self._off_btn.width(), 0)
        self._off_btn.clicked.connect(self._turn_off)

        # pairing card
        self._pair_card = GlassCard(self._on, radius=16, fill=QColor(255, 255, 255, 20))
        self._pair_card.setGeometry(0, 34, 292, 86)
        cap = ElideLabel("PAIRING CODE", ui_font(8.2, QFont.Weight.DemiBold), DIM_C, self._pair_card)
        f = cap._font
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.1)
        cap._font = f
        cap.setGeometry(16, 9, 150, 14)
        self._code_lbl = ElideLabel("000000", mono_font(31, QFont.Weight.DemiBold), WHITE, self._pair_card)
        self._code_lbl.setGeometry(16, 26, 180, 46)
        self._link_btn = PillButton("Link", "primary", self._pair_card, height=28, font_size=10.4, pad=22)
        self._refresh_btn = IconButton("refresh", 26, 13, self._pair_card, style="glass", tooltip="New code")
        rx = self._pair_card.width() - 14 - 26
        self._refresh_btn.move(rx, 46)
        self._link_btn.move(rx - 6 - self._link_btn.width(), 46)
        self._refresh_btn.clicked.connect(self._refresh_code)
        self._link_btn.clicked.connect(self._copy_link)

        # phones card
        self._phones_card = GlassCard(self._on, radius=16, fill=QColor(255, 255, 255, 20))
        self._phones_card.setGeometry(300, 34, 156, 86)
        pcap = ElideLabel("PHONES", ui_font(8.2, QFont.Weight.DemiBold), DIM_C, self._phones_card)
        f2 = pcap._font
        f2.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.1)
        pcap._font = f2
        pcap.setGeometry(14, 9, 56, 14)
        self._qr_btn = PillButton("Show QR", "ghost", self._phones_card, height=24, font_size=9.4, pad=14)
        self._qr_btn.move(self._phones_card.width() - self._qr_btn.width() - 8, 4)
        self._qr_btn.clicked.connect(self._show_qr)
        self._phones_count = ElideLabel("0", ui_font(24, QFont.Weight.DemiBold), WHITE, self._phones_card)
        self._phones_count.setGeometry(14, 28, 64, 30)
        self._phones_status = ElideLabel("No phones paired", ui_font(9.2), MUTED_C, self._phones_card)
        self._phones_status.setGeometry(14, 61, self._phones_card.width() - 26, 16)

        # mode pills
        px = 0
        for m in self.MODES:
            b = PillButton(m, "ghost", self._on, height=26, font_size=10.4, pad=18)
            b.move(px, 134)
            b.clicked.connect(lambda _=False, mode=m: self._set_mode(mode))
            self._mode_pills[m] = b
            px += b.width() + 6
        self._on_hint = ElideLabel("Open the link on your phone and enter the pairing code.",
                                   ui_font(9.6), DIM_C, self._on)
        self._on_hint.setGeometry(0, 165, W, 16)

        self._on.hide()

        phone = getattr(ctx, "phone", None)
        if phone is not None and hasattr(phone, "changed"):
            phone.changed.connect(self._sync)
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._prune)
        self._timer.start()
        self._sync()

    # ------------------------------------------------------------ sync
    def _phone(self):
        return getattr(self.ctx, "phone", None)

    def _sync(self):
        phone = self._phone()
        if phone is None:
            self._off.show()
            self._on.hide()
            return
        running = bool(getattr(phone, "running", False))
        if running:
            self._off.hide()
            self._on.show()
            self._code_lbl.setText(str(getattr(phone, "code", "") or "000000"))
            self._ip_lbl.setText(f"{phone.ip()}:{phone.port}")
            mode = str(getattr(phone, "mode", "Music") or "Music")
            for m, b in self._mode_pills.items():
                b.set_kind("primary" if m == mode else "ghost")
            self._update_phones()
        else:
            self._on.hide()
            self._off.show()

    def _phone_count(self) -> int:
        phone = self._phone()
        if phone is None:
            return 0
        now = time.time()
        phones = getattr(phone, "phones", {}) or {}
        live = {k: v for k, v in phones.items() if now - float(v or 0) < 20}
        if len(live) != len(phones):
            try:
                phone.phones = live
            except Exception:
                pass
        return len(live)

    def _update_phones(self):
        n = self._phone_count()
        phone = self._phone()
        if n > 0:
            self._dot.set_color(QColor(GREEN))
            self._status_lbl.setText("Phone Deck · Live")
            self._phones_count.setText(str(n))
            self._phones_status.setText("1 phone connected" if n == 1 else f"{n} phones connected")
        else:
            self._dot.set_color(QColor(AMBER))
            self._status_lbl.setText("Phone Deck · Waiting")
            self._phones_count.setText("0")
            self._phones_status.setText("No phones paired")
        self._link_btn.set_active(bool(phone and phone.running))

    def _prune(self):
        phone = self._phone()
        if phone is None or not getattr(phone, "running", False):
            return
        if self._phone_count() != int(self._phones_count.text() or "0"):
            self._update_phones()
        elif self._status_lbl.text() == "Phone Deck · Live" and self._phone_count() == 0:
            self._update_phones()

    # ------------------------------------------------------------ actions
    def _turn_on(self):
        phone = self._phone()
        if phone is None:
            self.toast("Phone Deck unavailable", "warn")
            return
        if phone.start():
            self.toast("Phone Deck is live on your local network", "success")
        else:
            self.toast(getattr(phone, "error", "") or "Could not start Phone Deck", "error")
        self._sync()

    def _turn_off(self):
        phone = self._phone()
        if phone is None:
            return
        phone.stop()
        self.toast("Phone Deck stopped", "info")
        self._sync()

    def _refresh_code(self):
        phone = self._phone()
        if phone is None:
            return
        phone.refresh()
        self._code_lbl.setText(str(phone.code))
        self.toast("New pairing code generated", "info")

    def _copy_link(self):
        phone = self._phone()
        if phone is None:
            return
        QApplication.clipboard().setText(phone.url())
        self.toast("Link copied to clipboard", "success")

    def _set_mode(self, mode: str):
        phone = self._phone()
        if phone is None:
            return
        phone.set_mode(mode)
        self._sync()

    def _get_the_app(self):
        phone = self._phone()
        if phone is None:
            return
        if not getattr(phone, "running", False):
            if not phone.start():
                self.toast(getattr(phone, "error", "") or "Could not start Phone Deck", "error")
                return
            self._sync()
        self._show_qr()

    def _show_qr(self):
        phone = self._phone()
        if phone is None or not getattr(phone, "running", False):
            self.toast("Turn on Phone Deck first", "info")
            return
        url = phone.url()
        code = str(phone.code)
        dlg = QDialog(self)
        dlg.setWindowTitle("Phone Deck QR")
        dlg.setModal(True)
        dlg.setFixedWidth(300)
        dlg.setStyleSheet("QDialog{background:#141416;} QLabel{color:#F4F2EE; background:transparent;}")
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(8)
        tl = QLabel("Scan with your phone camera", dlg)
        tl.setFont(ui_font(13, QFont.Weight.DemiBold))
        tl.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(tl)
        qr_lbl = QLabel(dlg)
        qr_lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        pm = self._make_qr(url)
        if not pm.isNull():
            qr_lbl.setPixmap(pm.scaled(224, 224, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation))
        else:
            qr_lbl.setText(url)
            qr_lbl.setWordWrap(True)
        lay.addWidget(qr_lbl)
        ul = QLabel(url, dlg)
        ul.setFont(mono_font(9.8))
        ul.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        ul.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ul.setWordWrap(True)
        lay.addWidget(ul)
        cod = QLabel(f"Pairing code  {code}", dlg)
        cod.setFont(mono_font(12.5, QFont.Weight.DemiBold))
        cod.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(cod)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, parent=dlg)
        box.button(QDialogButtonBox.StandardButton.Ok).setText("Done")
        box.accepted.connect(dlg.accept)
        lay.addWidget(box)
        dlg.exec()

    @staticmethod
    def _make_qr(data: str) -> QPixmap:
        try:
            import qrcode
            qr = qrcode.QRCode(border=2, box_size=8)
            qr.add_data(data)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
            w, h = img.size
            raw = img.tobytes("raw", "RGB")
            qi = QImage(raw, w, h, w * 3, QImage.Format.Format_RGB888).copy()
            return QPixmap.fromImage(qi)
        except Exception:
            return QPixmap()

    def on_show(self):
        self._sync()

    def on_hide(self):
        pass
