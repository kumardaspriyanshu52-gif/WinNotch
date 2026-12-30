"""Core panes (part D): Controls (sliders, toggles, power, Easy Snap, mixer), Launcher."""
from __future__ import annotations

import os
import subprocess
import threading
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import QWidget

import services
import win_utils
from pane_kit import (
    FormDialog, Pane, ToggleTile, VSlider, clear_layout, lbl, scroll_area,
)
from pages_a import ElideLabel
from theme import (
    AMBER, DIM, GREEN, INK, MUTED, RED, TEXT, mono_font, ui_font,
)
from widgets import (
    AccentSlider, EmptyHint, IconButton, PillButton, ToggleSwitch, draw_glyph, elide, paint_card,
    prep_painter,
)

WHITE = QColor(244, 242, 238)
DARK = QColor(12, 12, 14)
DIM_C = QColor(162, 160, 154)
MUTED_C = QColor(206, 203, 196)

_POWER_GUIDS = {
    "Battery": "a1841308-3541-4fab-bc81-f71556f20b4a",
    "Balanced": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "Performance": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
}


class _Segmented(QWidget):
    changed = Signal(str)

    def __init__(self, options, current: str, parent=None, height: int = 30, font_size: float = 10.6):
        super().__init__(parent)
        self._options = list(options)
        self._current = current if current in self._options else self._options[0]
        self._h = int(height)
        self._fs = float(font_size)
        self._hover = -1
        fm = QFontMetrics(ui_font(self._fs, QFont.Weight.DemiBold))
        self._widths = [max(54, fm.horizontalAdvance(o) + 24) for o in self._options]
        self.setFixedSize(sum(self._widths) + 8, self._h)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def current(self) -> str:
        return self._current

    def set_current(self, value: str):
        if value in self._options and value != self._current:
            self._current = value
            self.update()

    def _index_at(self, x: float) -> int:
        xx = x - 4.0
        if xx < 0:
            return -1
        acc = 0.0
        for i, w in enumerate(self._widths):
            if acc <= xx < acc + w:
                return i
            acc += w
        return -1

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def mouseMoveEvent(self, e):
        i = self._index_at(e.position().x())
        if i != self._hover:
            self._hover = i
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            i = self._index_at(e.position().x())
            if 0 <= i < len(self._options):
                opt = self._options[i]
                if opt != self._current:
                    self.changed.emit(opt)

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = float(self.width()), float(self.height())
        paint_card(p, QRectF(0.5, 0.5, w - 1, h - 1), h / 2.0,
                   QColor(255, 255, 255, 18), None, 1.0)
        f = ui_font(self._fs, QFont.Weight.DemiBold)
        p.setFont(f)
        x = 4.0
        for i, opt in enumerate(self._options):
            sw = float(self._widths[i])
            seg = QRectF(x, 4.0, sw, h - 8.0)
            if opt == self._current:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(WHITE)
                p.drawRoundedRect(seg, (h - 8.0) / 2.0, (h - 8.0) / 2.0)
                p.setPen(DARK)
            else:
                p.setPen(QColor(244, 242, 238, 240) if i == self._hover else QColor(244, 242, 238, 165))
            p.drawText(seg, int(Qt.AlignmentFlag.AlignCenter), opt)
            x += sw
        p.end()


# ====================================================================== Controls
class _MixerRow(QWidget):
    volumeChanged = Signal(int, float)

    def __init__(self, idx: int, name: str, value: float, parent=None):
        super().__init__(parent)
        self._idx = idx
        self.setFixedHeight(34)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._name = ElideLabel(name, ui_font(10.8, QFont.Weight.Medium), QColor(244, 242, 238, 235), self)
        self._name.setGeometry(8, 0, 136, 34)
        self.slider = AccentSlider(self, maximum=100.0, value=float(value), height=18)
        self.slider.setGeometry(144, 8, 232, 18)
        self._pct = ElideLabel(f"{int(round(value))}%", mono_font(9.4), MUTED_C, self,
                               align=Qt.AlignmentFlag.AlignRight)
        self._pct.setGeometry(380, 0, 48, 34)
        self.slider.valueChanged.connect(lambda v: self._pct.setText(f"{int(round(v))}%"))
        self.slider.released.connect(lambda v: self.volumeChanged.emit(self._idx, float(v)))

    def paintEvent(self, e):
        p = prep_painter(self)
        paint_card(p, QRectF(0.5, 1.5, self.width() - 1, self.height() - 3), 11.0,
                   QColor(255, 255, 255, 14), QColor(255, 255, 255, 22), 1.0)
        p.end()


class ControlsPage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=206):
        super().__init__(ctx, parent, W, H)
        self._sessions = []
        self._syncing = False

        self._main = QWidget(self)
        self._main.setGeometry(0, 0, W, H)
        self._main.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        # ---- vertical sliders
        self._bright = VSlider("brightness", self._main, value=50.0)
        self._bright.setGeometry(0, 0, 60, 148)
        self._vol_slider = VSlider("volume", self._main, value=50.0)
        self._vol_slider.setGeometry(68, 0, 60, 148)
        self._bcap = ElideLabel("Brightness", ui_font(9.8), DIM_C, self._main,
                                align=Qt.AlignmentFlag.AlignHCenter)
        self._bcap.setGeometry(0, 152, 64, 18)
        self._vcap = ElideLabel("Volume", ui_font(9.8), DIM_C, self._main,
                                align=Qt.AlignmentFlag.AlignHCenter)
        self._vcap.setGeometry(68, 152, 64, 18)

        # ---- toggle tiles
        self._tiles = {}
        wifi_on = bool((getattr(ctx.wifi, "info", {}) or {}).get("connected"))
        specs = [
            ("wifi", "wifi", "Wi-Fi", wifi_on, 138, 0),
            ("bt", "bluetooth", "Bluetooth", bool(ctx.settings.get("bt_enabled", False)), 298, 0),
            ("night", "moon", "Night light", bool(ctx.settings.get("night_light", False)), 138, 52),
            ("focus", "focus", "Focus", bool(ctx.settings.get("focus_assist", False)), 298, 52),
            ("sound", "volume", "Sound", True, 138, 104),
            ("mic", "mic", "Mic", not bool(getattr(ctx, "mic_muted", False)), 298, 104),
        ]
        self._tiles = {}
        for key, icon, label, checked, x, y in specs:
            t = ToggleTile(icon, label, checked, self._main)
            t.setGeometry(x, y, 152, 44)
            t.toggled.connect(lambda on, k=key: self._toggle_changed(k, on))
            self._tiles[key] = t

        # ---- power row
        self._power = _Segmented(["Battery", "Balanced", "Performance"],
                                 str(ctx.settings.get("power_mode") or "Balanced"), self._main)
        self._power.move(0, 172)
        self._power.changed.connect(self._set_power)
        self._snap_btn = PillButton("Easy Snap", "ghost", self._main, height=30, font_size=10.8)
        self._snap_btn.move(232, 172)
        self._snap_btn.clicked.connect(self._open_snap)
        self._mix_btn = PillButton("Volume Mixer", "ghost", self._main, height=30, font_size=10.8)
        self._mix_btn.move(self._snap_btn.x() + self._snap_btn.width() + 6, 172)
        self._mix_btn.clicked.connect(self._open_mixer)

        # ---- easy snap subpage
        self._snap = QWidget(self)
        self._snap.setGeometry(0, 0, W, H)
        self._snap.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._snap.hide()
        sb = PillButton("Back", "ghost", self._snap, height=26, font_size=10.6, icon="back")
        sb.move(0, 0)
        sb.clicked.connect(lambda: self._show_sub(""))
        st = ElideLabel("Easy Snap", ui_font(13.5, QFont.Weight.DemiBold), WHITE, self._snap)
        st.setGeometry(sb.width() + 8, 0, 160, 26)
        self._snap_state_lbl = ElideLabel("On", ui_font(10.4), MUTED_C, self._snap,
                                          align=Qt.AlignmentFlag.AlignRight)
        self._snap_state_lbl.setGeometry(W - 42 - 56, 0, 52, 26)
        self._snap_sw = ToggleSwitch(bool(ctx.settings.get("easy_snap", True)), self._snap)
        self._snap_sw.move(W - 42, 1)
        self._snap_sw.toggled.connect(self._snap_toggled)
        self._snap_state_lbl.setText("On" if self._snap_sw.isChecked() else "Off")
        desc = ElideLabel("Arrange the active window into a snap zone without dragging.",
                          ui_font(10.4), MUTED_C, self._snap)
        desc.setGeometry(0, 34, W, 18)
        cap = ElideLabel("SNAP LAYOUTS", ui_font(8.2, QFont.Weight.DemiBold), DIM_C, self._snap)
        f = cap._font
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.1)
        cap._font = f
        cap.setGeometry(0, 60, 200, 16)
        self._snap_btns = []
        sx = 0
        for frac_name, _layout in (("Left ½", "left_half"), ("Right ½", "right_half"),
                                   ("Left ⅓", "left_third"), ("Right ⅔", "right_two_thirds")):
            b = PillButton(frac_name, "ghost", self._snap, height=30, font_size=10.6, pad=20)
            b.move(sx, 80)
            b.clicked.connect(lambda _=False, L=_layout: self._snap_active_window(L))
            self._snap_btns.append(b)
            sx += b.width() + 6
        cap2 = ElideLabel("WINDOWS SHORTCUTS", ui_font(8.2, QFont.Weight.DemiBold), DIM_C, self._snap)
        f2 = cap2._font
        f2.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.1)
        cap2._font = f2
        cap2.setGeometry(0, 128, 220, 16)
        k1 = ElideLabel("Win + Z  —  open Snap layouts", ui_font(10.4), MUTED_C, self._snap)
        k1.setGeometry(0, 148, 300, 18)
        k2 = ElideLabel("Win + ← / →  —  snap left or right", ui_font(10.4), MUTED_C, self._snap)
        k2.setGeometry(0, 170, 300, 18)
        self._snap_msg = ElideLabel("", ui_font(10.2), AMBER, self._snap,
                                    align=Qt.AlignmentFlag.AlignRight)
        self._snap_msg.setGeometry(W - 220, 170, 220, 18)

        # ---- mixer subpage
        self._mixer = QWidget(self)
        self._mixer.setGeometry(0, 0, W, H)
        self._mixer.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._mixer.hide()
        mb = PillButton("Back", "ghost", self._mixer, height=26, font_size=10.6, icon="back")
        mb.move(0, 0)
        mb.clicked.connect(lambda: self._show_sub(""))
        mt = ElideLabel("Volume Mixer", ui_font(13.5, QFont.Weight.DemiBold), WHITE, self._mixer)
        mt.setGeometry(mb.width() + 8, 0, 200, 26)
        mcap = ElideLabel("MASTER", ui_font(8.2, QFont.Weight.DemiBold), DIM_C, self._mixer)
        fm = mcap._font
        fm.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.1)
        mcap._font = fm
        mcap.setGeometry(2, 36, 80, 16)
        self._mix_master = AccentSlider(self._mixer, maximum=100.0, value=50.0, height=18)
        self._mix_master.setGeometry(0, 56, 380, 18)
        self._mix_master_pct = ElideLabel("50%", mono_font(9.6), MUTED_C, self._mixer,
                                          align=Qt.AlignmentFlag.AlignRight)
        self._mix_master_pct.setGeometry(388, 56, 60, 18)
        self._mix_master.valueChanged.connect(lambda v: self._mix_master_pct.setText(f"{int(round(v))}%"))
        self._mix_master.released.connect(lambda v: self.ctx.volume.set(max(0.0, min(1.0, float(v) / 100.0))))
        self._mix_sa, self._mix_inner, self._mix_lay = scroll_area(self._mixer, 0, 82, W - 6, 122, spacing=4,
                                                                   margins=(0, 0, 4, 0))
        self._mix_msg = ElideLabel("", ui_font(10.4), DIM_C, self._mixer,
                                   align=Qt.AlignmentFlag.AlignHCenter)
        self._mix_msg.setGeometry(0, 110, W, 20)
        self._mix_msg.hide()

        # ---- external wiring
        try:
            ctx.volume.add_listener(self._on_volume_ext)
        except Exception:
            pass
        try:
            ctx.brightness.add_listener(self._on_bright_ext)
        except Exception:
            pass
        wifi = getattr(ctx, "wifi", None)
        if wifi is not None and hasattr(wifi, "changed"):
            wifi.changed.connect(self._on_wifi_changed)

        self._bright.released.connect(self._bright_released)
        self._vol_slider.released.connect(self._vol_released)

        self._refresh()

    # ------------------------------------------------------------ refresh / sync
    def on_show(self):
        self._show_sub("")
        self._refresh()

    def _refresh(self):
        try:
            st = self.ctx.volume.get()
        except Exception:
            st = None
        if st:
            scalar, muted = st
            self._vol_slider.set_value(float(scalar) * 100.0)
            self._tiles["sound"].setChecked(not bool(muted), emit=False)
            self._mix_master.set_value(float(scalar) * 100.0)
        b = getattr(self.ctx.brightness, "value", None)
        if b is not None:
            self._bright.set_value(float(b))
        info = getattr(self.ctx.wifi, "info", {}) or {}
        self._sync_wifi(info)

    def _sync_wifi(self, info: dict):
        connected = bool(info.get("connected"))
        ssid = str(info.get("ssid") or "")
        sig = info.get("signal") or 0
        t = self._tiles["wifi"]
        t.setChecked(connected, emit=False)
        t.setToolTip(f"Wi-Fi · {ssid} ({sig}%)" if connected else "Wi-Fi · not connected")

    def _on_wifi_changed(self, info):
        try:
            self._sync_wifi(dict(info or {}))
        except Exception:
            pass

    def _on_volume_ext(self, scalar, muted):
        QTimer.singleShot(0, lambda: self._apply_volume(scalar, muted))

    def _apply_volume(self, scalar, muted):
        self._vol_slider.set_value(float(scalar) * 100.0)
        self._tiles["sound"].setChecked(not bool(muted), emit=False)
        self._mix_master.set_value(float(scalar) * 100.0)

    def _on_bright_ext(self, value):
        if value is None:
            return
        QTimer.singleShot(0, lambda: self._bright.set_value(float(value)))

    # ------------------------------------------------------------ slider handlers
    def _bright_released(self, v: float):
        br = self.ctx.brightness
        if getattr(br, "supported", None) is False:
            self.toast("Brightness isn't supported on this display", "warn")
            return
        try:
            br.set(float(v))
        except Exception:
            self.toast("Could not change brightness", "warn")

    def _vol_released(self, v: float):
        try:
            self.ctx.volume.set(max(0.0, min(1.0, float(v) / 100.0)))
        except Exception:
            self.toast("Could not change volume", "warn")

    # ------------------------------------------------------------ toggles
    def _toggle_changed(self, key: str, on: bool):
        if key == "wifi":
            self._sync_wifi(getattr(self.ctx.wifi, "info", {}) or {})
            QDesktopServices.openUrl(QUrl("ms-settings:network-wifi"))
            self.toast("Opening Wi-Fi settings", "info")
        elif key == "bt":
            self.ctx.settings["bt_enabled"] = bool(on)
            self._save()
            self.toast("Bluetooth " + ("on" if on else "off") + " — managed in Windows settings", "info")
        elif key == "night":
            self.ctx.settings["night_light"] = bool(on)
            self._save()
            self.toast("Night light " + ("on" if on else "off"), "info")
        elif key == "focus":
            self.ctx.settings["focus_assist"] = bool(on)
            self._save()
            self.toast("Focus assist " + ("on" if on else "off"), "info")
        elif key == "sound":
            try:
                self.ctx.volume.set_mute(not bool(on))
            except Exception:
                pass
            self.toast("Sound " + ("on" if on else "muted"), "info")
        elif key == "mic":
            self.ctx.mic_muted = not bool(on)
            n = getattr(self.ctx, "notch", None)
            if n is not None and hasattr(n, "_refresh_mic_status"):
                try:
                    n._refresh_mic_status()
                except Exception:
                    pass
            self.toast("Microphone muted" if self.ctx.mic_muted else "Microphone live", "info")

    def _save(self):
        try:
            self.ctx.save_settings()
        except Exception:
            pass

    # ------------------------------------------------------------ power
    def _set_power(self, mode: str):
        guid = _POWER_GUIDS.get(mode)
        if not guid:
            return
        ok = False
        try:
            r = subprocess.run(["powercfg", "/setactive", guid], capture_output=True, timeout=8,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            ok = r.returncode == 0
        except Exception:
            ok = False
        if ok:
            self.ctx.settings["power_mode"] = mode
            self._save()
            self._power.set_current(mode)
            self.toast(f"Power mode: {mode}", "success")
        else:
            self.toast("Could not switch power mode — run WinNotch as admin?", "warn")
            self._power.set_current(str(self.ctx.settings.get("power_mode") or "Balanced"))
            self._power.update()

    # ------------------------------------------------------------ subpages
    def _show_sub(self, which: str):
        if which == "snap":
            self._main.hide()
            self._mixer.hide()
            self._snap_msg.setText("")
            self._snap.show()
        elif which == "mixer":
            self._main.hide()
            self._snap.hide()
            self._open_mixer_build()
            self._mixer.show()
        else:
            self._snap.hide()
            self._mixer.hide()
            self._main.show()

    def _open_snap(self):
        self._show_sub("snap")

    def _snap_toggled(self, on: bool):
        self.ctx.settings["easy_snap"] = bool(on)
        self._save()
        self._snap_state_lbl.setText("On" if on else "Off")
        self.toast("Easy Snap " + ("enabled" if on else "disabled"), "info")

    def _snap_active_window(self, layout: str):
        if not bool(self.ctx.settings.get("easy_snap", True)):
            self._snap_msg.setText("Enable Easy Snap first")
            return
        try:
            hwnd = win_utils.get_foreground_window()
        except Exception:
            hwnd = 0
        if not hwnd:
            self._snap_msg.setText("No active window found")
            return
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == os.getpid():
                self._snap_msg.setText("Focus the window you want to snap first")
                return
            screen = QGuiApplication.screenAt(self.cursor().pos()) or QGuiApplication.primaryScreen()
            if screen is None:
                self._snap_msg.setText("No display found")
                return
            g = screen.geometry()
            w, h = float(g.width()), float(g.height())
            x, y = float(g.x()), float(g.y())
            if layout == "left_half":
                rect = (x, y, w / 2.0, h)
            elif layout == "right_half":
                rect = (x + w / 2.0, y, w / 2.0, h)
            elif layout == "left_third":
                rect = (x, y, w / 3.0, h)
            else:
                rect = (x + w / 3.0, y, 2.0 * w / 3.0, h)
            from PySide6.QtCore import QRect
            phys = win_utils.logical_rect_to_physical(
                screen, QRect(int(round(rect[0])), int(round(rect[1])),
                              int(round(rect[2])), int(round(rect[3]))))
            if not phys:
                self._snap_msg.setText("Could not map the display rect")
                return
            px, py, pw, ph = phys
            SW_RESTORE = 9
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            if user32.IsZoomed(hwnd):
                user32.ShowWindow(hwnd, SW_RESTORE)
            ok = user32.SetWindowPos(hwnd, 0, int(px), int(py), int(pw), int(ph),
                                     SWP_NOZORDER | SWP_NOACTIVATE)
            self._snap_msg.setText("Snapped" if ok else "Couldn't move that window")
        except Exception as ex:
            self._snap_msg.setText("Snap failed")

    def _open_mixer(self):
        self._show_sub("mixer")

    def _open_mixer_build(self):
        clear_layout(self._mix_lay)
        self._sessions = []
        try:
            st = self.ctx.volume.get()
            if st:
                scalar, muted = st
                self._mix_master.set_value(float(scalar) * 100.0)
                self._mix_master_pct.setText(f"{int(round(float(scalar) * 100))}%")
        except Exception:
            pass
        rows = []
        try:
            from pycaw.pycaw import AudioUtilities
            sessions = AudioUtilities.GetAllSessions()
        except Exception:
            sessions = []
        for s in sessions:
            try:
                svc = getattr(s, "SimpleAudioVolume", None)
                if svc is None:
                    continue
                proc = getattr(s, "Process", None)
                if proc is not None:
                    try:
                        name = proc.name() or "Application"
                    except Exception:
                        name = "Application"
                else:
                    name = "System sounds"
                try:
                    val = float(svc.GetMasterVolume()) * 100.0
                except Exception:
                    val = 0.0
                rows.append((name, svc, val))
            except Exception:
                continue
        if not rows:
            self._mix_sa.hide()
            self._mix_msg.setText("No per-app audio sessions are available right now.")
            self._mix_msg.show()
            return
        self._mix_msg.hide()
        self._mix_sa.show()
        for idx, (name, svc, val) in enumerate(rows):
            row = _MixerRow(idx, name, val, self._mix_inner)
            row.volumeChanged.connect(lambda i, v, ss=svc: self._mixer_volume(ss, v))
            self._mix_lay.addWidget(row)
            self._sessions.append(svc)
        self._mix_lay.addStretch(1)

    def _mixer_volume(self, svc, v: float):
        try:
            f = max(0.0, min(1.0, float(v) / 100.0))
            try:
                if f > 0.0 and svc.GetMute():
                    svc.SetMute(0, None)
            except Exception:
                pass
            svc.SetMasterVolume(f, None)
        except Exception:
            self.toast("Could not change app volume", "warn")

    def on_hide(self):
        if self._snap.isVisible() or self._mixer.isVisible():
            self._show_sub("")


# ====================================================================== Launcher
class _CapTile(QWidget):
    clicked = Signal()

    def __init__(self, glyph_key: str, label: str, parent=None):
        super().__init__(parent)
        self._glyph = glyph_key
        self._label = label
        self._record = glyph_key == "record"
        self._rec_on = False
        self._elapsed = 0.0
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_recording(self, on: bool, elapsed: float | None = None):
        self._rec_on = bool(on)
        if elapsed is not None:
            self._elapsed = float(elapsed)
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
        paint_card(p, QRectF(0.5, 0.5, w - 1, h - 1), 14.0,
                   QColor(255, 255, 255, 32 if self._hover else 17), None, 1.0)
        if self._record:
            active = self._rec_on
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 69, 58, 235 if active else 50))
            p.drawEllipse(QPointF(22, h / 2.0), 11.5, 11.5)
            if active:
                p.setBrush(QColor(255, 255, 255, 245))
                p.drawRoundedRect(QRectF(18, h / 2.0 - 4, 8, 8), 1.5, 1.5)
            else:
                draw_glyph(p, QRectF(10, h / 2.0 - 12, 24, 24), "record", 12,
                           QColor(255, 150, 142, 245))
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 30))
            p.drawEllipse(QPointF(22, h / 2.0), 12.5, 12.5)
            draw_glyph(p, QRectF(10, h / 2.0 - 12, 24, 24), self._glyph, 12.5, WHITE)
        label = self._label
        if self._record and self._rec_on:
            label = f"Stop Rec · {int(self._elapsed // 60)}:{int(self._elapsed % 60):02d}"
        p.setFont(ui_font(11.2, QFont.Weight.DemiBold))
        p.setPen(WHITE if not (self._record and not self._rec_on) else QColor(244, 242, 238, 235))
        draw_r = w - 42 - (14 if (self._record and self._rec_on) else 0)
        p.drawText(QRectF(40, 0, draw_r, h), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), label, draw_r))
        if self._record and self._rec_on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 69, 58, 240))
            p.drawEllipse(QPointF(w - 14, h / 2.0), 4.0, 4.0)
        p.end()


def _app_glyph(target: str) -> str:
    t = (target or "").lower()
    if t.startswith(("http://", "https://", "www.")):
        return "globe"
    base = os.path.basename(t.replace("\\", "/"))
    if base.endswith(".exe"):
        return "apps"
    if os.path.isdir(target):
        return "folder"
    return "file"


class _LauncherSlot(QWidget):
    addRequested = Signal(int)
    openRequested = Signal(dict)
    removeRequested = Signal(int)

    def __init__(self, index: int, app: dict | None, parent=None):
        super().__init__(parent)
        self._index = index
        self._app = dict(app) if isinstance(app, dict) else None
        self._hover = False
        self._hover_x = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def _in_close(self, pos) -> bool:
        return self._app is not None and pos.x() >= self.width() - 34

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = self._hover_x = False
        self.update()

    def mouseMoveEvent(self, e):
        hx = self._in_close(e.position())
        if hx != self._hover_x:
            self._hover_x = hx
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or not self.rect().contains(e.position().toPoint()):
            return
        if self._app is None:
            self.addRequested.emit(self._index)
        elif self._in_close(e.position()):
            self.removeRequested.emit(self._index)
        else:
            self.openRequested.emit(self._app)

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = float(self.width()), float(self.height())
        if self._app is None:
            pen = QPen(QColor(255, 255, 255, 96 if self._hover else 64), 1.1, Qt.PenStyle.DashLine)
            pen.setDashPattern([4, 3])
            p.setPen(pen)
            p.setBrush(QColor(255, 255, 255, 20 if self._hover else 9))
            p.drawRoundedRect(QRectF(0.75, 0.75, w - 1.5, h - 1.5), 12, 12)
            f = ui_font(10.6, QFont.Weight.DemiBold)
            fm = QFontMetrics(f)
            txt = "Add shortcut"
            tw = fm.horizontalAdvance(txt)
            total = 14 + 5 + tw
            x = (w - total) / 2.0
            draw_glyph(p, QRectF(x - 2, 0, 16, h), "plus", 11, QColor(244, 242, 238, 220))
            p.setFont(f)
            p.setPen(QColor(244, 242, 238, 220))
            p.drawText(QRectF(x + 16, 0, tw + 6, h), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), txt)
            p.end()
            return
        paint_card(p, QRectF(0.5, 0.5, w - 1, h - 1), 12.0,
                   QColor(255, 255, 255, 32 if self._hover else 17),
                   QColor(255, 255, 255, 46 if self._hover else 24), 1.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 28))
        p.drawEllipse(QPointF(19, h / 2.0), 11.0, 11.0)
        name = str(self._app.get("name") or "Shortcut")
        target = str(self._app.get("target") or "")
        draw_glyph(p, QRectF(8, h / 2.0 - 11, 22, 22), _app_glyph(target), 11, QColor(244, 242, 238, 235))
        p.setFont(ui_font(10.8, QFont.Weight.Medium))
        p.setPen(QColor(244, 242, 238, 240))
        p.drawText(QRectF(37, 0, w - 37 - 26, h), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(QFontMetrics(p.font()), name, w - 37 - 26))
        if self._hover or self._hover_x:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(12, 12, 14, 225 if self._hover_x else 170))
            p.drawEllipse(QPointF(w - 17, h / 2.0), 9, 9)
            draw_glyph(p, QRectF(w - 26, h / 2.0 - 9, 18, 18), "close", 8,
                       QColor(255, 255, 255, 255 if self._hover_x else 210))
        p.end()


class _RecentThumb(QWidget):
    clicked = Signal(str)

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self._path = path
        self._hover = False
        self._pm = QPixmap(path)
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setToolTip(os.path.basename(path))

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self._path)

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        path = QPainterPath()
        path.addRoundedRect(r, 7, 7)
        if not self._pm.isNull():
            pm = self._pm.scaled(QSize(56, 56), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                 Qt.TransformationMode.SmoothTransformation)
            sx = max(0, (pm.width() - 28) // 2)
            sy = max(0, (pm.height() - 28) // 2)
            p.save()
            p.setClipPath(path)
            p.drawPixmap(0, 0, pm, sx, sy, 28, 28)
            p.restore()
        else:
            p.fillPath(path, QColor(255, 255, 255, 26))
            draw_glyph(p, r, "image", 12, QColor(244, 242, 238, 190))
        p.setPen(QPen(QColor(255, 255, 255, 190 if self._hover else 52), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


class LauncherPage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=160):
        super().__init__(ctx, parent, W, H)
        self._rec_active = False
        self._rec_elapsed = 0.0
        self._thumbs = []

        self._tiles = [
            _CapTile("camera", "Screenshot", self),
            _CapTile("scissors", "Snip", self),
            _CapTile("record", "Record", self),
        ]
        for i, (t, x) in enumerate(zip(self._tiles, (0, 155, 310))):
            t.setGeometry(x, 0, 145, 42)
        self._tiles[0].clicked.connect(lambda: self._screenshot("full"))
        self._tiles[1].clicked.connect(lambda: self._screenshot("region"))
        self._tiles[2].clicked.connect(self._toggle_record)
        self._rec_tile = self._tiles[2]

        self._slots: list[_LauncherSlot] = []
        self._slot_positions = [(0, 50), (155, 50), (310, 50), (0, 88), (155, 88), (310, 88)]

        rcap = ElideLabel("RECENT", ui_font(8.0, QFont.Weight.DemiBold), DIM_C, self)
        f = rcap._font
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
        rcap._font = f
        rcap.setGeometry(0, 128, 52, 24)
        self._recent_empty = ElideLabel("No captures yet", ui_font(9.8), DIM_C, self)
        self._recent_empty.setGeometry(54, 128, 220, 24)

        rec = getattr(ctx, "recorder", None)
        if rec is not None:
            for name, cb in (("started", self._on_rec_started), ("stopped", self._on_rec_stopped),
                             ("failed", self._on_rec_failed), ("elapsed", self._on_rec_elapsed)):
                sig = getattr(rec, name, None)
                if sig is not None:
                    try:
                        sig.connect(cb)
                    except Exception:
                        pass
            self._rec_active = bool(getattr(rec, "active", False))

        self._reload_slots()
        self._reload_recents()
        self._rec_tile.set_recording(self._rec_active, self._rec_elapsed)

    # ------------------------------------------------------------ capture ops
    def _screenshot(self, mode: str):
        n = getattr(self.ctx, "notch", None)
        if n is not None and hasattr(n, "start_screenshot"):
            try:
                n.start_screenshot(mode)
                return
            except Exception as ex:
                self.toast(f"Screenshot failed: {ex}", "error")
                return
        self.toast("Screenshot unavailable", "warn")

    def _toggle_record(self):
        rec = getattr(self.ctx, "recorder", None)
        if rec is None:
            self.toast("Recorder unavailable", "warn")
            return
        try:
            rec.toggle()
        except Exception as ex:
            self.toast(f"Recorder failed: {ex}", "error")

    # ------------------------------------------------------------ recorder signals
    def _on_rec_started(self):
        self._rec_active = True
        self._rec_elapsed = 0.0
        self._rec_tile.set_recording(True, 0.0)
        self.toast("Recording started — GIF saves to Pictures\\WinNotch", "info")

    def _on_rec_elapsed(self, sec: float):
        self._rec_active = True
        self._rec_elapsed = float(sec)
        self._rec_tile.set_recording(True, self._rec_elapsed)

    def _on_rec_stopped(self, path: str):
        self._rec_active = False
        self._rec_tile.set_recording(False, 0.0)
        if path:
            self.toast("Recording saved to " + os.path.basename(str(path)), "success")
        self._reload_recents()

    def _on_rec_failed(self, msg: str):
        self._rec_active = False
        self._rec_tile.set_recording(False, 0.0)
        self.toast(str(msg or "Recording failed"), "error")

    # ------------------------------------------------------------ launcher slots
    def _reload_slots(self):
        for s in self._slots:
            s.setParent(None)
            s.deleteLater()
        self._slots = []
        raw = self.ctx.settings.get("launcher_apps")
        apps = [a for a in raw if isinstance(a, dict) and (a.get("target") or "")] if isinstance(raw, list) else []
        apps = apps[:6]
        entries = apps + ([None] if len(apps) < 6 else [])
        for i, app in enumerate(entries):
            s = _LauncherSlot(i, app, self)
            x, y = self._slot_positions[i]
            s.setGeometry(x, y, 145, 34)
            s.addRequested.connect(self._add_app)
            s.openRequested.connect(self._open_app)
            s.removeRequested.connect(self._remove_app)
            s.show()
            self._slots.append(s)

    def _save(self):
        try:
            self.ctx.save_settings()
        except Exception:
            pass

    def _add_app(self, _idx: int):
        raw = self.ctx.settings.get("launcher_apps")
        apps = [a for a in raw if isinstance(a, dict)] if isinstance(raw, list) else []
        if len(apps) >= 6:
            self.toast("Launcher is full — remove a shortcut first", "warn")
            return
        dlg = FormDialog(self, "Add launcher shortcut", [
            ("Name", "e.g. Notepad", "", False),
            ("Target", "App, folder, URL or command", "", False),
        ], "Add")
        if not dlg.exec():
            return
        name, target = dlg.values()
        target = (target or "").strip()
        if not target:
            self.toast("Enter a target to launch", "warn")
            return
        name = (name or "").strip()
        if not name:
            base = os.path.basename(target.replace("\\", "/").split("?")[0].rstrip("/")) or target
            if not target.lower().startswith(("http://", "https://")) and base.endswith(".exe"):
                base = base[:-4]
            name = base[:32]
        apps.append({"name": name[:36], "target": target})
        self.ctx.settings["launcher_apps"] = apps[:6]
        self._save()
        self._reload_slots()
        self.toast("Shortcut added", "success")

    def _remove_app(self, idx: int):
        raw = self.ctx.settings.get("launcher_apps")
        apps = [a for a in raw if isinstance(a, dict)] if isinstance(raw, list) else []
        if 0 <= idx < len(apps):
            removed = apps.pop(idx)
            self.ctx.settings["launcher_apps"] = apps
            self._save()
            self._reload_slots()
            self.toast(f"Removed {removed.get('name', 'shortcut')}", "info")

    def _open_app(self, app: dict):
        target = str(app.get("target") or "").strip()
        if not target:
            return
        low = target.lower()
        name = str(app.get("name") or "Shortcut")
        try:
            if low.startswith(("http://", "https://", "www.")):
                web = getattr(self.ctx, "web", None)
                if web is not None:
                    web.open_url(target, app_window=True)
                else:
                    QDesktopServices.openUrl(QUrl(target if "://" in target else "https://" + target))
                return
            expanded = os.path.expandvars(os.path.expanduser(target))
            if os.path.exists(expanded):
                services.open_path(expanded)
                return
            subprocess.Popen(target, shell=True, cwd=os.path.expanduser("~"),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as ex:
            self.toast(f"Could not launch {name}: {ex}", "error")

    # ------------------------------------------------------------ recents
    def _capture_folder(self):
        return win_utils.pictures_dir() / "WinNotch"

    def _reload_recents(self):
        for t in self._thumbs:
            t.setParent(None)
            t.deleteLater()
        self._thumbs = []
        folder = self._capture_folder()
        files = []
        try:
            if folder.exists():
                for p in folder.iterdir():
                    try:
                        if p.is_file() and p.suffix.lower() in (".png", ".gif", ".jpg", ".jpeg", ".bmp"):
                            files.append((p.stat().st_mtime, p))
                    except Exception:
                        continue
        except Exception:
            files = []
        files.sort(key=lambda t: t[0], reverse=True)
        pick = [p for _, p in files[:8]]
        if not pick:
            self._recent_empty.show()
            return
        self._recent_empty.hide()
        for i, p in enumerate(pick):
            th = _RecentThumb(str(p), self)
            th.move(54 + i * 34, 126)
            th.clicked.connect(self._open_path)
            th.show()
            self._thumbs.append(th)

    def _open_path(self, path: str):
        try:
            services.open_path(path)
        except Exception:
            self.toast("Could not open capture", "warn")

    def on_show(self):
        self._reload_recents()
        rec = getattr(self.ctx, "recorder", None)
        if rec is not None:
            self._rec_active = bool(getattr(rec, "active", False))
            self._rec_tile.set_recording(self._rec_active, self._rec_elapsed)
