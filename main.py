"""WinNotch — a MacBook-style Dynamic Island / notch for Windows, OpenPixel edition.

Run with pythonw.exe (no console) or python.exe for debugging.
Set WINNOTCH_DEMO=1 to start with a simulated media session (no music app needed).
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import traceback
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _install_excepthook():
    def hook(exc_type, exc, tb):
        try:
            import win_utils
            win_utils.log("UNCAUGHT EXCEPTION:\n" + "".join(traceback.format_exception(exc_type, exc, tb)))
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc, tb)
    sys.excepthook = hook


_install_excepthook()

from PySide6.QtCore import QObject, QPoint, QTimer  # noqa: E402
from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon  # noqa: E402

import services  # noqa: E402
import win_utils  # noqa: E402
from media import DemoMedia, MediaService  # noqa: E402
from models import ClipboardModel, ShelfModel  # noqa: E402
from notch import NotchWindow  # noqa: E402
from pages import TAB_SPECS  # noqa: E402
from theme import PAGE_QSS, register_fonts, ui_font  # noqa: E402
from widgets import Toast  # noqa: E402

SERVER_NAME = "WinNotch-Instance-" + (os.environ.get("USERNAME") or "user")

EXTRA_QSS = """
QMenu { padding: 6px 4px; }
QMenu::item { padding: 7px 26px 7px 12px; min-width: 214px; }
QMenu::item:disabled { color: #8A8780; }
QToolTip { background: #141418; color: #F4F2EE; border: 1px solid rgba(255,255,255,0.14); padding: 4px 8px; }
"""

_MARK_ON = "\u2713 "
_MARK_OFF = "     "


class AppContext(QObject):
    """Shared application state handed to the notch window, tray and menus."""

    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.settings = win_utils.load_settings()
        self.icon = QIcon(str(win_utils.APP_DIR / "assets" / "winnotch.ico"))
        self.demo = (os.environ.get("WINNOTCH_DEMO", "") or "").strip().lower() in ("1", "true", "yes", "on")

        # ---- core WinNotch services
        self.volume = win_utils.VolumeController()
        self.brightness = win_utils.BrightnessController()
        self.wifi = win_utils.WifiMonitor()
        self.toast = Toast()
        self.clip_model = ClipboardModel(app.clipboard())
        self.shelf = ShelfModel(self.settings, self.save_settings)
        self.media = DemoMedia() if self.demo else MediaService()
        self.mic_muted = False

        # ---- OpenPixel feature services
        self.web = services.WebLauncher(self.settings, self.save_settings)
        self.recorder = services.GifRecorder()
        self.notifications = services.NotificationService()
        self.mic = services.MicMonitor()
        self.phone = services.PhoneDeckService(self.settings, self.save_settings,
                                               state_cb=lambda: self.media.state())
        self.github = services.GitHubService()
        self.ai_usage = services.AIUsageService()
        self.ai_chat = services.AIChatService(self.settings, self.save_settings)
        self.discord = services.DiscordService(self.settings, self.save_settings)
        self.wallpapers = services.WallpaperService(self.settings, self.save_settings)
        self.phone.action.connect(self._handle_phone_action)

        self.notch: NotchWindow | None = None
        self.tray: QSystemTrayIcon | None = None
        self.tray_menu: QMenu | None = None
        self.server: QLocalServer | None = None

    # ---------------------------------------------------------------- settings
    def save_settings(self):
        return win_utils.save_settings(self.settings)

    def set_hover_expand(self, value: bool):
        value = bool(value)
        self.settings["hover_expand"] = value
        self.save_settings()
        if self.notch is not None:
            self.notch.set_hover_expand(value)
            self.notch._toast_cb(
                "Expand on hover enabled" if value else "Expand on hover disabled — click the notch to open",
                "info")

    def set_autostart(self, value: bool):
        value = bool(value)
        ok = win_utils.set_autostart(value)
        if not ok:
            if self.notch is not None:
                self.notch._toast_cb("Could not update the startup setting — see the log", "warn")
            return
        actually = win_utils.get_autostart()
        if self.notch is not None:
            if actually:
                self.notch._toast_cb("WinNotch will start with Windows", "success")
            else:
                self.notch._toast_cb("WinNotch won't start with Windows", "info")

    def move_next_display(self):
        n = self.notch
        if n is None:
            return
        from PySide6.QtGui import QGuiApplication
        screens = QGuiApplication.screens()
        if len(screens) < 2:
            n._toast_cb("Only one display detected — connect a second monitor to move WinNotch", "info")
            return
        try:
            idx = screens.index(n.screen_obj)
        except ValueError:
            idx = 0
        nxt = screens[(idx + 1) % len(screens)]
        self.settings["screen"] = nxt.name()
        self.save_settings()
        n.move_to_screen(nxt.name())
        n._toast_cb(f"Moved WinNotch to {nxt.name()}", "success")

    # ---------------------------------------------------------------- phone deck
    def open_tab(self, key: str):
        n = self.notch
        if n is None:
            return
        n.show()
        n.raise_()
        n.select_tab(key)
        n.expand(pinned=True)

    def toggle_phone_deck(self):
        p = self.phone
        n = self.notch
        if p.running:
            p.stop()
            if n is not None:
                n._toast_cb("Phone Deck stopped", "info")
            return
        if p.start():
            if n is not None:
                n._toast_cb(f"Phone Deck live at {p.url()}", "success")
        else:
            if n is not None:
                n._toast_cb(p.error or "Could not start Phone Deck", "error")

    def show_phone_qr(self):
        n = self.notch
        if n is None:
            return
        n.show()
        n.select_tab("phone")
        n.expand(pinned=True)
        page = getattr(n, "_pages", {}).get("phone")
        if page is not None:
            QTimer.singleShot(60, getattr(page, "_show_qr", lambda: None))

    def clear_notifications(self):
        n = self.notch
        ok = self.notifications.clear_all()
        if n is not None:
            n._toast_cb("Notifications cleared" if ok else "No notifications to clear", "info" if ok else "warn")

    def _handle_phone_action(self, action, value=None):
        """Actions sent from the Phone Deck web page (runs on the Qt main thread)."""
        act = str(action or "")
        try:
            if act == "prev":
                self.media.command("prev")
            elif act == "toggle":
                self.media.command("toggle")
            elif act == "next":
                self.media.command("next")
            elif act in ("click", "rclick"):
                user32 = ctypes.windll.user32
                down, up = (0x0002, 0x0004) if act == "click" else (0x0008, 0x0010)
                user32.mouse_event(down, 0, 0, 0, 0)
                user32.mouse_event(up, 0, 0, 0, 0)
            elif act == "move":
                dx = float((value or {}).get("dx", 0.0)) if isinstance(value, dict) else 0.0
                dy = float((value or {}).get("dy", 0.0)) if isinstance(value, dict) else 0.0

                class _POINT(ctypes.Structure):
                    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

                user32 = ctypes.windll.user32
                pt = _POINT()
                if user32.GetCursorPos(ctypes.byref(pt)):
                    user32.SetCursorPos(int(pt.x + dx), int(pt.y + dy))
            elif act == "app":
                target = str(value or "")
                if target == "notepad":
                    subprocess.Popen(["notepad.exe"])
                elif target == "explorer":
                    subprocess.Popen(["explorer.exe"])
                elif target == "calc":
                    subprocess.Popen(["calc.exe"])
                elif target == "browser":
                    self.web.open_url("https://www.google.com")
                elif target == "terminal":
                    try:
                        subprocess.Popen(["wt.exe"], cwd=os.path.expanduser("~"))
                    except Exception:
                        subprocess.Popen(["powershell.exe"], cwd=os.path.expanduser("~"))
                elif target == "settings":
                    os.startfile("ms-settings:")  # type: ignore[attr-defined]
            elif act in ("volup", "voldown", "mute"):
                if act == "mute":
                    self.volume.toggle_mute()
                else:
                    st = self.volume.get()
                    if st is not None:
                        scalar, _muted = st
                        delta = 0.05 if act == "volup" else -0.05
                        self.volume.set(max(0.0, min(1.0, float(scalar) + delta)))
            elif act == "screenshot":
                if self.notch is not None:
                    self.notch.start_screenshot("full")
            elif act == "lock":
                ctypes.windll.user32.LockWorkStation()
            elif act == "sleep":
                ctypes.windll.powrprof.SetSuspendState(False, True, False)
        except Exception as e:
            win_utils.log(f"phone action {act!r} failed: {e!r}")

    # ---------------------------------------------------------------- activation
    def on_second_instance(self):
        n = self.notch
        if n is None:
            return
        n.show()
        n.raise_()
        n.expand(pinned=True)
        try:
            n.activateWindow()
        except Exception:
            pass

    # ---------------------------------------------------------------- menus
    def populate_menu(self, menu: QMenu):
        menu.clear()
        n = self.notch
        a = menu.addAction("Expand WinNotch")
        a.triggered.connect(lambda checked=False: self.on_second_instance())

        sub = menu.addMenu("Open tab")
        for key, _spec, label in TAB_SPECS:
            act = sub.addAction(label)
            act.triggered.connect(lambda checked=False, k=key: self.open_tab(k))

        menu.addSeparator()

        hover_on = bool(self.settings.get("hover_expand", True))
        a = menu.addAction((_MARK_ON if hover_on else _MARK_OFF) + "Expand on hover")
        a.triggered.connect(lambda checked=False, v=not hover_on: self.set_hover_expand(v))

        auto_on = win_utils.get_autostart()
        a = menu.addAction((_MARK_ON if auto_on else _MARK_OFF) + "Start with Windows")
        a.triggered.connect(lambda checked=False, v=not auto_on: self.set_autostart(v))

        a = menu.addAction("Move to next display")
        a.triggered.connect(lambda checked=False: self.move_next_display())

        menu.addSeparator()

        deck_on = bool(getattr(self.phone, "running", False))
        a = menu.addAction("Stop Phone Deck" if deck_on else "Start Phone Deck")
        a.triggered.connect(lambda checked=False: self.toggle_phone_deck())
        a = menu.addAction("Show Phone Deck QR…")
        a.triggered.connect(lambda checked=False: self.show_phone_qr())

        rec = getattr(self, "recorder", None)
        rec_on = bool(getattr(rec, "active", False)) if rec is not None else False
        a = menu.addAction("Stop recording" if rec_on else "Start recording (GIF)")
        a.triggered.connect(lambda checked=False: (rec.toggle() if rec is not None else None))

        a = menu.addAction("Take full screenshot")
        a.triggered.connect(lambda checked=False: (n.start_screenshot("full") if n is not None else None))
        a = menu.addAction("Take region screenshot")
        a.triggered.connect(lambda checked=False: (n.start_screenshot("region") if n is not None else None))
        a = menu.addAction("Clear notifications")
        a.triggered.connect(lambda checked=False: self.clear_notifications())

        menu.addSeparator()
        a = menu.addAction("Quit WinNotch")
        a.triggered.connect(lambda checked=False: self.quit())

    def build_menu(self, parent=None) -> QMenu:
        menu = QMenu(parent)
        self.populate_menu(menu)
        return menu

    # ---------------------------------------------------------------- lifecycle
    def quit(self):
        try:
            self.save_settings()
        except Exception:
            pass
        try:
            if self.tray is not None:
                self.tray.hide()
        except Exception:
            pass
        self.shutdown()
        self.app.quit()

    def shutdown(self):
        try:
            self.save_settings()
        except Exception:
            pass
        for name in ("notifications", "mic", "wifi", "phone"):
            svc = getattr(self, name, None)
            if svc is not None:
                try:
                    svc.stop()
                except Exception:
                    pass
        rec = getattr(self, "recorder", None)
        if rec is not None:
            try:
                if getattr(rec, "active", False):
                    rec.stop()
            except Exception:
                pass
        wp = getattr(self, "wallpapers", None)
        if wp is not None:
            try:
                timer = getattr(wp, "_timer", None)
                if timer is not None:
                    timer.stop()
            except Exception:
                pass
        try:
            if self.server is not None:
                self.server.close()
            self.toast.hide()
        except Exception:
            pass


def _make_tray(ctx: AppContext) -> QSystemTrayIcon:
    tray = QSystemTrayIcon(ctx.icon)
    tray.setToolTip("WinNotch — Dynamic Island for Windows")
    menu = QMenu()
    menu.aboutToShow.connect(lambda: ctx.populate_menu(menu))
    ctx.populate_menu(menu)
    tray.setContextMenu(menu)
    ctx.tray_menu = menu

    def on_activated(reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick,
                      QSystemTrayIcon.ActivationReason.MiddleClick):
            ctx.on_second_instance()

    tray.activated.connect(on_activated)
    tray.show()
    return tray


def main() -> int:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WinNotch.Desktop.App")
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("WinNotch")
    app.setApplicationDisplayName("WinNotch")
    app.setOrganizationName("WinNotch")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    register_fonts()
    app.setStyleSheet(PAGE_QSS + EXTRA_QSS)
    app.setFont(ui_font(13))

    # ---- single instance: if WinNotch is already running, ask it to show itself and exit
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if sock.waitForConnected(250):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(400)
        sock.disconnectFromServer()
        return 0

    ctx = AppContext(app)
    app.setWindowIcon(ctx.icon)
    win_utils.log(f"WinNotch starting (pid={os.getpid()}, demo={ctx.demo})")

    # ---- local server used by later launches / shortcuts to pop the notch open
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    if not server.listen(SERVER_NAME):
        QLocalServer.removeServer(SERVER_NAME)
        server.listen(SERVER_NAME)
    ctx.server = server

    def _on_new_connection():
        while server.hasPendingConnections():
            c = server.nextPendingConnection()
            if c is None:
                continue
            try:
                c.waitForReadyRead(150)
                c.readAll()
            except Exception:
                pass
            try:
                c.disconnectFromServer()
            except Exception:
                pass
            c.deleteLater()
        ctx.on_second_instance()

    server.newConnection.connect(_on_new_connection)

    # ---- UI
    notch = NotchWindow(ctx)
    ctx.notch = notch
    ctx.wifi.start()
    try:
        ctx.notifications.start()
    except Exception:
        pass
    try:
        ctx.mic.start()
    except Exception:
        pass
    if QSystemTrayIcon.isSystemTrayAvailable():
        ctx.tray = _make_tray(ctx)

    app.aboutToQuit.connect(ctx.shutdown)

    notch.show()

    # seed clipboard history with whatever is on the clipboard right now
    QTimer.singleShot(300, ctx.clip_model._on_changed)

    def startup_toast():
        if ctx.demo:
            msg = "WinNotch demo mode — simulated media is playing"
        else:
            msg = "WinNotch is running — hover over the notch"
        notch._toast_cb(msg, "info")

    QTimer.singleShot(900, startup_toast)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
