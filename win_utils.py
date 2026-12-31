"""Windows integrations + small helpers for WinNotch."""
from __future__ import annotations

import base64
import copy
import ctypes
import datetime as _dt
import json
import os
import re
import subprocess
import sys
import threading
import time
import winreg
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QObject, Signal

APP_DIR = Path(__file__).resolve().parent
APPDATA_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "WinNotch"
SETTINGS_FILE = APPDATA_DIR / "settings.json"
LOG_FILE = APPDATA_DIR / "winnotch.log"
CREATE_NO_WINDOW = 0x08000000
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "WinNotch"

DEFAULT_SETTINGS = {
    "hover_expand": True,
    "screen": "",
    "shelf": [],
    "web_sites": [],
    "api_keys": {},
    "snippets": [],
    "clipboard_pins": [],
    "reminders": [],
    "pinned_widgets": [],
    "launcher_apps": [],
    "wallpaper_dir": "",
    "wallpaper_current": "",
    "wallpaper_fit": "Fill",
    "wallpaper_rotation": "Off",
    "phone_deck_mode": "Music",
    "discord_client_id": "",
    "discord_access_token": "",
    "discord_channels": [],
    "github_user": "",
    "terminal_shell": "cmd",
    "keep_low_ram": False,
    "ollama_model": "",
    "power_mode": "Balanced",
    "easy_snap": True,
    "easy_snap_layout": 0,
    "bt_enabled": False,
    "night_light": False,
    "focus_assist": False,
}


# ------------------------------------------------------------------ logging
def log(msg: str) -> None:
    try:
        APPDATA_DIR.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 400_000:
            try:
                LOG_FILE.unlink()
            except OSError:
                pass
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{_dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n")
    except Exception:
        pass


# ------------------------------------------------------------------ secrets (Windows DPAPI)
_DPAPI_PREFIX = "dpapi:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_transform(data: bytes, protect: bool) -> bytes | None:
    """Encrypt/decrypt bytes for the current Windows user via DPAPI."""
    if not data:
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(data, len(data))
        pin = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        pout = _DATA_BLOB()
        if protect:
            fn = crypt32.CryptProtectData
            fn.argtypes = [ctypes.POINTER(_DATA_BLOB), wintypes.LPCWSTR, ctypes.c_void_p,
                           ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DATA_BLOB)]
        else:
            fn = crypt32.CryptUnprotectData
            fn.argtypes = [ctypes.POINTER(_DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p,
                           ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DATA_BLOB)]
        fn.restype = wintypes.BOOL
        if not fn(ctypes.byref(pin), None, None, None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(pout)):
            return None
        try:
            return ctypes.string_at(pout.pbData, pout.cbData)
        finally:
            kernel32.LocalFree.argtypes = [ctypes.c_void_p]
            kernel32.LocalFree.restype = ctypes.c_void_p
            kernel32.LocalFree(ctypes.cast(pout.pbData, ctypes.c_void_p))
    except Exception:
        return None


class SecretEncryptionError(RuntimeError):
    """Raised when Windows DPAPI cannot encrypt a secret; never fall back to plaintext."""


def protect_secret(value) -> str:
    text = "" if value is None else str(value)
    if not text or text.startswith(_DPAPI_PREFIX):
        return text
    blob = _dpapi_transform(text.encode("utf-8"), True)
    if blob is None:
        raise SecretEncryptionError("Windows DPAPI encryption failed")
    return _DPAPI_PREFIX + base64.b64encode(blob).decode("ascii")


def unprotect_secret(value) -> str:
    if not isinstance(value, str):
        return ""
    if not value.startswith(_DPAPI_PREFIX):
        return value
    try:
        blob = base64.b64decode(value[len(_DPAPI_PREFIX):])
    except Exception:
        return ""
    raw = _dpapi_transform(blob, False)
    if raw is None:
        return ""
    return raw.decode("utf-8", "replace")


def _encrypt_settings(data: dict) -> dict:
    out = copy.deepcopy(data)
    keys = out.get("api_keys")
    if isinstance(keys, dict):
        out["api_keys"] = {str(k): protect_secret(v) for k, v in keys.items()}
    tok = out.get("discord_access_token")
    if isinstance(tok, str) and tok:
        out["discord_access_token"] = protect_secret(tok)
    return out


def _decrypt_settings(data: dict) -> dict:
    keys = data.get("api_keys")
    if isinstance(keys, dict):
        data["api_keys"] = {str(k): unprotect_secret(v) for k, v in keys.items()}
    tok = data.get("discord_access_token")
    if isinstance(tok, str) and tok:
        data["discord_access_token"] = unprotect_secret(tok)
    return data


# ------------------------------------------------------------------ settings
def load_settings() -> dict:
    data = dict(DEFAULT_SETTINGS)
    try:
        if SETTINGS_FILE.exists():
            raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data.update(raw)
                _decrypt_settings(data)
    except Exception as e:
        log(f"settings load failed: {e!r}")
    return data


def save_settings(data: dict) -> bool:
    """Persist settings; refuse to write if any secret cannot be encrypted (fail closed)."""
    tmp = None
    try:
        APPDATA_DIR.mkdir(parents=True, exist_ok=True)
        # _encrypt_settings raises SecretEncryptionError before anything is written,
        # so a failed DPAPI call can never leave an API key/token in plaintext on disk.
        payload = _encrypt_settings(data)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, SETTINGS_FILE)
        return True
    except SecretEncryptionError:
        log("settings save cancelled: Windows DPAPI could not encrypt secrets; nothing was written")
        try:
            if tmp is not None and tmp.exists():
                tmp.unlink()
        except Exception:
            pass
        return False
    except Exception as e:
        log(f"settings save failed: {e!r}")
        try:
            if tmp is not None and tmp.exists():
                tmp.unlink()
        except Exception:
            pass
        return False


# ------------------------------------------------------------------ formatting
def human_size(n: float) -> str:
    try:
        n = float(n)
    except Exception:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{int(n)} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def fmt_time(seconds: float, force_hours: bool = False) -> str:
    try:
        seconds = max(0, int(round(float(seconds))))
    except Exception:
        seconds = 0
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h or force_hours:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def fmt_long_time(seconds: float) -> str:
    """1h 14m / 14m / 40s - for battery / timers."""
    try:
        seconds = max(0, int(seconds))
    except Exception:
        return ""
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"


def time_ago(ts: float) -> str:
    d = max(0, time.time() - ts)
    if d < 45:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} hr ago"
    return f"{int(d // 86400)} d ago"


def pictures_dir() -> Path:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            val, _ = winreg.QueryValueEx(k, "My Pictures")
            p = Path(os.path.expandvars(val))
            if p.exists():
                return p
    except Exception:
        pass
    return Path.home() / "Pictures"


# ------------------------------------------------------------------ windows api helpers
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetForegroundWindow.restype = wintypes.HWND


def get_foreground_window() -> int:
    try:
        return int(_user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def window_rect(hwnd: int):
    """Return (l, t, r, b) screen rect of a window using the DWM visible frame bounds."""
    if not hwnd:
        return None
    try:
        rect = wintypes.RECT()
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd), wintypes.DWORD(9),  # DWMWA_EXTENDED_FRAME_BOUNDS
            ctypes.byref(rect), ctypes.sizeof(rect))
        if hr != 0:
            if not _user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
                return None
        l, t, r, b = rect.left, rect.top, rect.right, rect.bottom
        if r - l < 40 or b - t < 40:
            return None
        return (l, t, r, b)
    except Exception:
        return None


def is_window_visible(hwnd: int) -> bool:
    try:
        return bool(_user32.IsWindowVisible(wintypes.HWND(hwnd))) and not bool(_user32.IsIconic(wintypes.HWND(hwnd)))
    except Exception:
        return False


# ------------------------------------------------------------------ monitor geometry (glass backdrop capture)
class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]


_MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                      ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
_user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
_user32.GetMonitorInfoW.restype = wintypes.BOOL
_user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, _MONITORENUMPROC, wintypes.LPARAM]
_user32.EnumDisplayMonitors.restype = wintypes.BOOL


def list_monitors():
    """[(device_name, (l, t, r, b))] for every monitor, in physical desktop pixels."""
    out = []

    def _cb(hmon, hdc, lprc, lparam):
        mi = _MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(mi)
        if _user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcMonitor
            out.append((str(mi.szDevice), (r.left, r.top, r.right, r.bottom)))
        return True

    try:
        _user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(_cb), 0)
    except Exception as e:
        log(f"list_monitors failed: {e!r}")
    return out


def monitor_bounds_for_screen(screen):
    """Physical pixel rect (l, t, r, b) of the monitor backing a Qt QScreen (matched by device name)."""
    mons = list_monitors()
    if not mons:
        return None
    want = ""
    try:
        want = str(screen.name() or "").lower()
    except Exception:
        pass
    for dev, rect in mons:
        if dev.lower() == want:
            return rect
    # fall back to the monitor at the Qt screen's scaled origin
    try:
        g = screen.geometry()
        dpr = float(screen.devicePixelRatio() or 1.0)
        px, py = int(g.x() * dpr), int(g.y() * dpr)
        for dev, rect in mons:
            if rect[0] == px and rect[1] == py:
                return rect
    except Exception:
        pass
    prim = [rect for dev, rect in mons if rect[0] == 0 and rect[1] == 0]
    return prim[0] if prim else mons[0][1]


def logical_rect_to_physical(screen, rect) -> tuple[int, int, int, int] | None:
    """Map a global Qt-logical rect on `screen` to physical desktop pixels for screen capture."""
    try:
        mon = monitor_bounds_for_screen(screen)
        if mon is None:
            return None
        g = screen.geometry()
        dpr = float(screen.devicePixelRatio() or 1.0)
        l = mon[0] + (rect.x() - g.x()) * dpr
        t = mon[1] + (rect.y() - g.y()) * dpr
        r = mon[0] + (rect.x() + rect.width() - g.x()) * dpr
        b = mon[1] + (rect.y() + rect.height() - g.y()) * dpr
        return (int(round(l)), int(round(t)), int(round(r)), int(round(b)))
    except Exception as e:
        log(f"logical_rect_to_physical failed: {e!r}")
        return None


# ------------------------------------------------------------------ volume (pycaw)
class VolumeController:
    """Master volume + mute of the default output device."""

    def __init__(self):
        self._vol = None
        self._ok = None
        self._lock = threading.Lock()
        self.device_name = ""
        self._listeners = []

    def _ensure(self) -> bool:
        if self._ok is not None:
            return self._ok
        with self._lock:
            if self._ok is not None:
                return self._ok
            try:
                from pycaw.pycaw import AudioUtilities
                dev = AudioUtilities.GetSpeakers()
                self._vol = dev.EndpointVolume
                try:
                    self.device_name = dev.FriendlyName or ""
                except Exception:
                    self.device_name = ""
                self._ok = True
            except Exception as e:
                log(f"volume init failed: {e!r}")
                self._ok = False
            return self._ok

    def add_listener(self, cb):
        """cb(scalar, muted) is called whenever the app changes volume/mute."""
        self._listeners.append(cb)

    def _notify(self, scalar=None, muted=None):
        if scalar is None or muted is None:
            st = self.get()
            if st is None:
                return
            scalar, muted = st
        for cb in list(self._listeners):
            try:
                cb(scalar, muted)
            except Exception:
                pass

    def get(self):
        if not self._ensure():
            return None
        try:
            return float(self._vol.GetMasterVolumeLevelScalar()), bool(self._vol.GetMute())
        except Exception as e:
            log(f"volume get failed: {e!r}")
            return None

    def set(self, scalar: float) -> None:
        if not self._ensure():
            return
        scalar = max(0.0, min(1.0, float(scalar)))
        try:
            if scalar > 0.0 and self._vol.GetMute():
                self._vol.SetMute(0, None)
            self._vol.SetMasterVolumeLevelScalar(scalar, None)
            self._notify(scalar, False if scalar > 0 else bool(self._vol.GetMute()))
        except Exception as e:
            log(f"volume set failed: {e!r}")

    def set_mute(self, muted: bool) -> None:
        if not self._ensure():
            return
        try:
            self._vol.SetMute(1 if muted else 0, None)
            self._notify()
        except Exception as e:
            log(f"volume mute failed: {e!r}")

    def toggle_mute(self) -> None:
        if not self._ensure():
            return
        try:
            self._vol.SetMute(0 if self._vol.GetMute() else 1, None)
            self._notify()
        except Exception as e:
            log(f"volume toggle failed: {e!r}")


# ------------------------------------------------------------------ brightness (WMI via PowerShell, laptop panels)
def _run_ps(script: str, timeout: float = 10.0) -> str:
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
        return out.stdout.decode("utf-8", "ignore").strip()
    except Exception:
        return ""


class BrightnessController:
    """Display brightness for laptop panels (WMI WmiMonitorBrightness)."""

    def __init__(self):
        self.value = None
        self.supported = None
        self._target = None
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._listeners = []
        threading.Thread(target=self._loop, name="WinNotchBrightness", daemon=True).start()

    def add_listener(self, cb):
        self._listeners.append(cb)

    def _notify(self):
        for cb in list(self._listeners):
            try:
                cb(self.value)
            except Exception:
                pass

    def _loop(self):
        out = _run_ps("try { [int](Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | Select-Object -First 1 -ExpandProperty CurrentBrightness) } catch { }")
        m = re.search(r"\d+", out)
        if m:
            self.value = max(0, min(100, int(m.group(0))))
            self.supported = True
        else:
            self.supported = False
            self.value = None
        last_set = self.value
        while True:
            self._wake.wait(0.4)
            self._wake.clear()
            with self._lock:
                target = self._target
                self._target = None
            if target is None or not self.supported:
                continue
            target = int(max(1, min(100, round(target))))
            if target == last_set:
                continue
            last_set = target
            _run_ps("$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction SilentlyContinue | Select-Object -First 1;"
                    f" if ($m) {{ [void]$m.WmiSetBrightness(1, {target}) }}")
            self.value = target

    def set(self, value: float) -> None:
        if not self.supported:
            return
        value = max(1, min(100, int(round(float(value)))))
        self.value = value
        with self._lock:
            self._target = value
        self._wake.set()
        self._notify()


# ------------------------------------------------------------------ wifi (netsh)
class WifiMonitor(QObject):
    changed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.info = {"connected": False, "ssid": "", "signal": 0}
        self._stop = False
        self._thread = threading.Thread(target=self._loop, name="WinNotchWifi", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop = True

    @staticmethod
    def _query() -> dict:
        try:
            out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True,
                                 timeout=6, creationflags=CREATE_NO_WINDOW)
            txt = out.stdout.decode("utf-8", "ignore")
            lines = [l.strip() for l in txt.splitlines()]
            data = {}
            for l in lines:
                if ":" in l:
                    k, v = l.split(":", 1)
                    k = k.strip().lower()
                    if k in ("state", "ssid", "signal", "name"):
                        data.setdefault(k, v.strip())
            connected = data.get("state", "").lower() == "connected" and bool(data.get("ssid"))
            sig = 0
            m = re.search(r"(\d+)", data.get("signal", ""))
            if m:
                sig = int(m.group(1))
            return {"connected": connected, "ssid": data.get("ssid", "") if connected else "", "signal": sig}
        except Exception:
            return {"connected": False, "ssid": "", "signal": 0}

    def _loop(self):
        while not self._stop:
            info = self._query()
            if info != self.info:
                self.info = info
                try:
                    self.changed.emit(dict(info))
                except Exception:
                    pass
            for _ in range(60):
                if self._stop:
                    return
                time.sleep(0.1)


# ------------------------------------------------------------------ autostart
def _launch_command() -> str:
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    if not pyw.exists():
        pyw = exe
    return f'"{pyw}" "{APP_DIR / "main.py"}"'


def get_autostart() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, AUTOSTART_NAME)
            return bool(val)
    except Exception:
        return False


def set_autostart(enabled: bool) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, AUTOSTART_NAME, 0, winreg.REG_SZ, _launch_command())
            else:
                try:
                    winreg.DeleteValue(k, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception as e:
        log(f"autostart failed: {e!r}")
        return False
