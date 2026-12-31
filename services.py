"""Backend services for WinNotch's OpenPixel-style feature panels.

Everything here is dependency-light and fails soft: a feature that needs
hardware, network access or a local app that is not present reports a useful
message instead of taking the notch down.
"""
from __future__ import annotations

import ctypes
import datetime as _dt
import hmac
import io
import json
import math
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
import webbrowser
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

import win_utils

CREATE_NO_WINDOW = 0x08000000


# ====================================================================== small helpers
def _requests():
    try:
        import requests
        return requests
    except Exception:
        return None


def _run_thread(fn, *args, **kwargs):
    t = threading.Thread(target=fn, args=args, kwargs=kwargs, daemon=True)
    t.start()
    return t


def _decode(b: bytes) -> str:
    if not b:
        return ""
    for enc in ("utf-8", sys.getpreferredencoding(False) or "cp1252", "cp437"):
        try:
            return b.decode(enc)
        except Exception:
            continue
    return b.decode("utf-8", "replace")


AI_SCREENSHOT_NAME = "winnotch_ai_screen.png"


def ai_screenshot_path() -> str:
    return os.path.join(tempfile.gettempdir(), AI_SCREENSHOT_NAME)


def cleanup_ai_screenshot(path: str = "") -> None:
    """Delete the temporary AI screenshot after use; only ever touches that exact file in %TEMP%."""
    try:
        target = os.path.abspath(path or ai_screenshot_path())
        base = os.path.abspath(tempfile.gettempdir())
        if os.path.normcase(os.path.dirname(target)) != os.path.normcase(base):
            return
        if os.path.basename(target).lower() != AI_SCREENSHOT_NAME:
            return
        if os.path.isfile(target):
            os.remove(target)
    except Exception:
        pass


# ====================================================================== web / YouTube / apps
DEFAULT_WEB_SITES = [
    {"id": "ytmusic", "title": "YT Music", "subtitle": "youtube.com", "url": "https://music.youtube.com/", "icon": "ytmusic"},
    {"id": "youtube", "title": "YouTube", "subtitle": "youtube.com", "url": "https://www.youtube.com/", "icon": "youtube"},
    {"id": "spotify", "title": "Spotify", "subtitle": "spotify.com", "url": "https://open.spotify.com/", "icon": "spotify"},
]

_BROWSER_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
]


class WebLauncher:
    """Opens web apps as chromeless browser app windows (Edge/Chrome ``--app``)."""

    def __init__(self, settings: dict, save_cb):
        self.settings = settings
        self.save_cb = save_cb

    @staticmethod
    def find_browser() -> str:
        for p in _BROWSER_CANDIDATES:
            if p and os.path.isfile(p):
                return p
        for name in ("msedge", "chrome", "brave", "firefox"):
            p = shutil.which(name)
            if p:
                return p
        return ""

    def open_url(self, url: str, app_window: bool = True):
        url = (url or "").strip()
        if not url:
            return False
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
            url = "https://" + url
        browser = self.find_browser()
        try:
            if app_window and browser:
                subprocess.Popen([browser, f"--app={url}", "--new-window"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            webbrowser.open(url)
            return True
        except Exception as e:
            win_utils.log(f"open_url failed: {e!r}")
            try:
                webbrowser.open(url)
                return True
            except Exception:
                return False

    def sites(self) -> list[dict]:
        custom = self.settings.get("web_sites")
        if not isinstance(custom, list):
            custom = []
        out = list(DEFAULT_WEB_SITES)
        for s in custom:
            if isinstance(s, dict) and s.get("url") and s.get("title"):
                out.append({
                    "id": str(s.get("id") or f"site-{len(out)}"),
                    "title": str(s.get("title")),
                    "subtitle": str(s.get("subtitle") or re.sub(r"^https?://", "", str(s["url"])).split("/")[0]),
                    "url": str(s["url"]),
                    "icon": str(s.get("icon") or "custom"),
                })
        return out

    def add_site(self, title: str, url: str) -> bool:
        url = (url or "").strip()
        title = (title or "").strip() or re.sub(r"^https?://", "", url).split("/")[0]
        if not url:
            return False
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
            url = "https://" + url
        host = re.sub(r"^https?://", "", url).split("/")[0]
        custom = self.settings.get("web_sites")
        if not isinstance(custom, list):
            custom = []
        custom.append({"id": f"site-{int(time.time() * 1000)}", "title": title[:40],
                       "subtitle": host, "url": url, "icon": "custom"})
        self.settings["web_sites"] = custom
        try:
            self.save_cb()
        except Exception:
            pass
        return True

    def remove_site(self, site_id: str):
        custom = self.settings.get("web_sites")
        if isinstance(custom, list):
            self.settings["web_sites"] = [s for s in custom if isinstance(s, dict) and s.get("id") != site_id]
            try:
                self.save_cb()
            except Exception:
                pass


# ====================================================================== screen -> GIF recorder
class GifRecorder(QObject):
    """Tiny screen recorder that writes an animated GIF to Pictures/WinNotch."""

    started = Signal()
    stopped = Signal(str)          # saved path (or "")
    failed = Signal(str)
    elapsed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False
        self._frames = []
        self._t0 = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(180)
        self._timer.timeout.connect(self._grab)
        self._max_frames = 500

    def toggle(self):
        if self.active:
            self.stop()
        else:
            self.start()

    def start(self):
        if self.active:
            return
        self._frames = []
        self._t0 = time.monotonic()
        self.active = True
        self._timer.start()
        self.started.emit()

    def _grab(self):
        if not self.active:
            return
        try:
            from PIL import ImageGrab
            im = ImageGrab.grab(all_screens=True).convert("RGB")
            w, h = im.size
            if w > 960:
                im = im.resize((960, max(1, int(h * 960 / w))), resample=1)
            self._frames.append(im)
        except Exception as e:
            win_utils.log(f"recorder grab failed: {e!r}")
        self.elapsed.emit(time.monotonic() - self._t0)
        if len(self._frames) >= self._max_frames:
            self.stop()

    def stop(self):
        if not self.active:
            return
        self.active = False
        self._timer.stop()
        frames = list(self._frames)
        self._frames = []
        secs = max(0.0, time.monotonic() - self._t0)
        if not frames:
            self.stopped.emit("")
            return

        def _save():
            path = ""
            try:
                out_dir = win_utils.pictures_dir() / "WinNotch"
                out_dir.mkdir(parents=True, exist_ok=True)
                path = str(out_dir / f"Recording_{_dt.datetime.now():%Y%m%d_%H%M%S}.gif")
                frames[0].save(path, save_all=True, append_images=frames[1:],
                               duration=180, loop=0, optimize=False)
            except Exception as e:
                win_utils.log(f"recorder save failed: {e!r}")
                self.failed.emit(f"Could not save recording: {e}")
                path = ""
            self.stopped.emit(path)

        _run_thread(_save)


# ====================================================================== notifications (WinRT)
class NotificationService(QObject):
    changed = Signal(list)
    badge = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self.available = False
        self.reason = ""
        self._stop = False
        self._thread = None
        self._listener = None
        self._kinds = None

    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="WinNotchNotify", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True

    def _init_winrt(self) -> bool:
        try:
            from winrt.windows.ui.notifications import NotificationKinds
            from winrt.windows.ui.notifications.management import UserNotificationListener
            listener = UserNotificationListener.current
            status = int(listener.get_access_status())
            if status == 0:  # Unspecified -> ask once
                try:
                    listener.request_access_async().get()
                    status = int(listener.get_access_status())
                except Exception:
                    pass
            if status != 1:  # 1 == Allowed
                self.reason = "Notifications access is off — allow it in Windows Settings > Privacy & security > Notifications"
                return False
            self._listener = listener
            self._kinds = NotificationKinds.TOAST
            self.available = True
            return True
        except Exception as e:
            self.reason = "Windows notification listener is unavailable"
            win_utils.log(f"notification listener unavailable: {e!r}")
            return False

    def _loop(self):
        if not self._init_winrt():
            try:
                self.changed.emit([])
            except Exception:
                pass
            return
        while not self._stop:
            try:
                op = self._listener.get_notifications_async(self._kinds)
                result = op.get()
                out = []
                for n in result:
                    try:
                        ai = n.app_info
                        app_name = "Notification"
                        try:
                            app_name = ai.display_info.display_name or app_name
                        except Exception:
                            pass
                        title, body = "", ""
                        try:
                            vis = n.notification.visual
                            for b in vis.bindings:
                                texts = [t.text for t in b.get_text_elements() if getattr(t, "text", "")]
                                if texts:
                                    title = texts[0]
                                    body = "\n".join(texts[1:])[:400] if len(texts) > 1 else ""
                                    break
                        except Exception:
                            pass
                        ct = n.creation_time
                        try:
                            ts = ct.timestamp()
                        except Exception:
                            ts = time.time()
                        out.append({"id": int(n.id), "app": str(app_name), "title": title or str(app_name),
                                    "body": body, "ts": ts})
                    except Exception:
                        continue
                out.sort(key=lambda x: x.get("ts", 0), reverse=True)
                if out != self.items:
                    self.items = out
                    self.changed.emit(list(out))
                    self.badge.emit(len(out))
            except Exception as e:
                win_utils.log(f"notification poll failed: {e!r}")
            for _ in range(36):
                if self._stop:
                    return
                time.sleep(0.1)

    def clear_all(self) -> bool:
        if not self._listener:
            return False
        try:
            self._listener.clear_notifications_async().get()
            self.items = []
            self.changed.emit([])
            self.badge.emit(0)
            return True
        except Exception as e:
            win_utils.log(f"clear notifications failed: {e!r}")
            return False

    def dismiss(self, nid: int) -> bool:
        if not self._listener:
            return False
        try:
            self._listener.remove_notification(nid)
            self.items = [x for x in self.items if x.get("id") != nid]
            self.changed.emit(list(self.items))
            self.badge.emit(len(self.items))
            return True
        except Exception as e:
            win_utils.log(f"dismiss notification failed: {e!r}")
            return False


# ====================================================================== microphone / audio device helpers
class _WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD),
                ("nSamplesPerSec", wintypes.DWORD), ("nAvgBytesPerSec", wintypes.DWORD),
                ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD),
                ("cbSize", wintypes.WORD)]


class _WAVEHDR(ctypes.Structure):
    _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD),
                ("dwBytesRecorded", wintypes.DWORD), ("dwUser", ctypes.c_void_p),
                ("dwFlags", wintypes.DWORD), ("dwLoops", wintypes.DWORD),
                ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_void_p)]


def measure_mic_level(ms: int = 90) -> float:
    """Record a short 8 kHz mono snippet with winmm and return RMS level 0..1."""
    try:
        winmm = ctypes.WinDLL("winmm")
        WAVE_MAPPER = 0xFFFFFFFF
        WAVE_FORMAT_PCM = 1
        CALLBACK_NULL = 0
        rate = 16000
        n_samples = max(160, int(rate * max(40, ms) / 1000.0))
        nbytes = n_samples * 2
        wfx = _WAVEFORMATEX()
        wfx.wFormatTag = WAVE_FORMAT_PCM
        wfx.nChannels = 1
        wfx.nSamplesPerSec = rate
        wfx.wBitsPerSample = 16
        wfx.nBlockAlign = 2
        wfx.nAvgBytesPerSec = rate * 2
        wfx.cbSize = 0
        hwi = ctypes.c_void_p()
        winmm.waveInOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint,
                                     ctypes.POINTER(_WAVEFORMATEX), ctypes.c_void_p,
                                     ctypes.c_void_p, ctypes.c_uint]
        winmm.waveInOpen.restype = ctypes.c_uint
        rc = winmm.waveInOpen(ctypes.byref(hwi), WAVE_MAPPER, ctypes.byref(wfx), None, None, CALLBACK_NULL)
        if rc != 0:
            return 0.0
        try:
            winmm.waveInPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), ctypes.c_uint]
            winmm.waveInAddBuffer.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), ctypes.c_uint]
            winmm.waveInStart.argtypes = [ctypes.c_void_p]
            winmm.waveInStop.argtypes = [ctypes.c_void_p]
            winmm.waveInReset.argtypes = [ctypes.c_void_p]
            winmm.waveInUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), ctypes.c_uint]
            winmm.waveInClose.argtypes = [ctypes.c_void_p]
            buf = ctypes.create_string_buffer(nbytes)
            hdr = _WAVEHDR()
            hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
            hdr.dwBufferLength = nbytes
            winmm.waveInPrepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))
            winmm.waveInAddBuffer(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))
            if winmm.waveInStart(hwi) != 0:
                return 0.0
            time.sleep(max(0.04, ms / 1000.0) + 0.02)
            winmm.waveInStop(hwi)
            winmm.waveInReset(hwi)
            n = int(getattr(hdr, "dwBytesRecorded", 0) or nbytes)
            n = min(nbytes, max(2, n) - (max(2, n) % 2))
            raw = bytes(buf.raw[:n])
            if len(raw) < 2:
                return 0.0
            vals = struct.unpack("<%dh" % (len(raw) // 2), raw)
            rms = math.sqrt(sum(v * v for v in vals) / max(1, len(vals))) / 32768.0
            return max(0.0, min(1.0, rms * 3.2))
        finally:
            try:
                winmm.waveInClose(hwi)
            except Exception:
                pass
    except Exception:
        return 0.0


class MicMonitor(QObject):
    """Polls the default microphone in a daemon thread and emits a smoothed level."""

    levelChanged = Signal(float)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.level = 0.0
        self.running = False
        self._stop = False
        self._thread = None
        self._ok_seen = False

    def start(self):
        if self._thread is not None:
            self.running = True
            return
        self.running = True
        self._thread = threading.Thread(target=self._loop, name="WinNotchMic", daemon=True)
        self._thread.start()

    def stop(self):
        self.running = False
        self._stop = True

    def _loop(self):
        while not self._stop:
            if not self.running:
                time.sleep(0.15)
                continue
            try:
                lv = measure_mic_level(80)
            except Exception:
                lv = 0.0
            self.level += (lv - self.level) * 0.55
            try:
                self.levelChanged.emit(float(self.level))
            except Exception:
                pass
            time.sleep(0.11)


class AudioTestService:
    @staticmethod
    def play_test_tone(freq: float = 523.25, seconds: float = 0.65):
        try:
            import winsound
            rate = 44100
            n = int(rate * seconds)
            frames = bytearray()
            for i in range(n):
                env = min(1.0, i / 1200.0) * min(1.0, (n - i) / 2200.0)
                v = int(11000 * env * math.sin(2 * math.pi * freq * i / rate))
                frames += struct.pack("<h", v)
            bio = io.BytesIO()
            with wave.open(bio, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(bytes(frames))
            winsound.PlaySound(bio.getvalue(), winsound.SND_MEMORY | winsound.SND_ASYNC)
            return True
        except Exception as e:
            win_utils.log(f"test tone failed: {e!r}")
            return False

    @staticmethod
    def list_cameras() -> list[str]:
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "Get-PnpDevice -Class Camera -Status OK -ErrorAction SilentlyContinue | "
                 "Select-Object -ExpandProperty FriendlyName"],
                capture_output=True, timeout=8, creationflags=CREATE_NO_WINDOW)
            names = [l.strip() for l in _decode(out.stdout).splitlines() if l.strip()]
            return names
        except Exception:
            return []


# ====================================================================== Phone Deck (tiny LAN remote)
_PHONE_HTML = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>WinNotch Phone Deck</title>
<style>
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;background:#090a0d;color:#f4f2ee;font-family:Segoe UI,system-ui,sans-serif;padding:18px 16px 36px}
h1{font-size:22px;margin:0 0 2px}p{color:#a2a09a;margin:0 0 16px;font-size:13px}
.card{background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.15);border-radius:18px;padding:14px;margin-bottom:12px}
.tabs{display:flex;gap:6px;margin-bottom:12px;flex-wrap:wrap}
.tab{flex:1;min-width:64px;padding:9px 8px;border-radius:14px;background:rgba(255,255,255,.08);border:0;color:#cecbc4;font-weight:600;font-size:13px}
.tab.on{background:#f4f2ee;color:#0c0c0e}
.panel{display:none}.panel.on{display:block}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
button.big{border:0;border-radius:16px;background:rgba(255,255,255,.10);color:#f4f2ee;padding:16px 8px;font-size:15px;font-weight:600}
button.big.white{background:#f4f2ee;color:#0c0c0e}
button.big:active{transform:scale(.97)}
#pad{height:300px;border-radius:20px;background:rgba(255,255,255,.07);border:1px dashed rgba(255,255,255,.25);display:flex;align-items:center;justify-content:center;color:#a2a09a;touch-action:none}
.row{display:flex;gap:8px;margin-top:8px}.row button{flex:1}
input{border:1px solid rgba(255,255,255,.2);background:rgba(255,255,255,.07);color:#f4f2ee;border-radius:12px;padding:10px;font-size:15px;width:100%}
#code{letter-spacing:4px;font-weight:700;font-size:18px;text-align:center}
.msg{font-size:12px;color:#a2a09a;margin-top:8px;min-height:15px}
</style></head><body>
<h1>WinNotch <span style="color:#a2a09a">Deck</span></h1><p id="status">Connecting…</p>
<div class="card"><input id="code" inputmode="numeric" maxlength="6" placeholder="Pairing code"><div class="msg" id="msg"></div></div>
<div class="tabs">
<button class="tab on" data-m="music">Music</button><button class="tab" data-m="pad">Trackpad</button>
<button class="tab" data-m="apps">Apps</button><button class="tab" data-m="volume">Volume</button>
<button class="tab" data-m="pc">PC</button></div>
<div class="panel on" id="p-music"><div class="card"><div style="font-size:19px;font-weight:600" id="track">Nothing playing</div><div style="color:#a2a09a;margin-top:4px" id="artist">Open a media app on your PC</div></div>
<div class="grid"><button class="big" data-a="prev">⏮</button><button class="big white" data-a="toggle">⏯</button><button class="big" data-a="next">⏭</button></div></div>
<div class="panel" id="p-pad"><div id="pad">Drag here to move the cursor</div><div class="row"><button class="big" data-a="click">Left click</button><button class="big" data-a="rclick">Right click</button></div></div>
<div class="panel" id="p-apps"><div class="grid">
<button class="big" data-a="app" data-v="notepad">Notepad</button><button class="big" data-a="app" data-v="explorer">Explorer</button><button class="big" data-a="app" data-v="calc">Calculator</button>
<button class="big" data-a="app" data-v="browser">Browser</button><button class="big" data-a="app" data-v="terminal">Terminal</button><button class="big" data-a="app" data-v="settings">Settings</button></div></div>
<div class="panel" id="p-volume"><div class="grid"><button class="big" data-a="volup">Vol +</button><button class="big white" data-a="mute">Mute</button><button class="big" data-a="voldown">Vol −</button></div></div>
<div class="panel" id="p-pc"><div class="grid"><button class="big" data-a="screenshot">Screenshot</button><button class="big" data-a="lock">Lock PC</button><button class="big" data-a="sleep">Sleep</button></div></div>
<script>
const code=document.getElementById('code'),msg=document.getElementById('msg'),status=document.getElementById('status');
code.value=localStorage.getItem('wn_code')||''; code.oninput=()=>{localStorage.setItem('wn_code',code.value);poll()};
document.querySelectorAll('.tab').forEach(b=>b.onclick=()=>{document.querySelectorAll('.tab').forEach(x=>x.classList.remove('on'));b.classList.add('on');document.querySelectorAll('.panel').forEach(x=>x.classList.remove('on'));document.getElementById('p-'+b.dataset.m).classList.add('on')});
async function act(a,v){try{const r=await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-WinNotch':'1'},body:JSON.stringify({code:code.value.trim(),action:a,value:v||''})});const j=await r.json();msg.textContent=j.ok?'':'Wrong pairing code';if(!j.ok)setTimeout(poll,10)}catch(e){msg.textContent='PC unreachable'}}
document.querySelectorAll('[data-a]').forEach(b=>b.onclick=()=>act(b.dataset.a,b.dataset.v));
let last=null;const pad=document.getElementById('pad');
pad.addEventListener('pointerdown',e=>{pad.setPointerCapture(e.pointerId);last=[e.clientX,e.clientY];pad.style.background='rgba(255,255,255,.13)'});
pad.addEventListener('pointermove',e=>{if(!last)return;const dx=e.clientX-last[0],dy=e.clientY-last[1];last=[e.clientX,e.clientY];if(Math.abs(dx)+Math.abs(dy)>0)act('move',{dx:dx*1.8,dy:dy*1.8})});
pad.addEventListener('pointerup',()=>{last=null;pad.style.background='rgba(255,255,255,.07)'});
async function poll(){try{const r=await fetch('/api/state?code='+encodeURIComponent(code.value.trim()));const j=await r.json();status.textContent=j.ok?('Connected · '+j.mode+' mode · '+j.phones+' phone(s)'):(j.reason||'Enter the pairing code shown on your PC');if(j.ok){document.getElementById('track').textContent=j.title||'Nothing playing';document.getElementById('artist').textContent=j.artist||'';msg.textContent=''}}catch(e){status.textContent='PC unreachable — same Wi-Fi?'}}
setInterval(poll,1800);poll();
</script></body></html>"""


class PhoneDeckService(QObject):
    """Local Wi-Fi remote for the notch: media, trackpad, apps, volume and PC actions."""

    action = Signal(str, object)
    changed = Signal()
    port = 47825

    def __init__(self, settings: dict, save_cb, state_cb=None, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.save_cb = save_cb
        self.state_cb = state_cb
        self.server = None
        self.thread = None
        self.code = self._new_code()
        self.mode = str(settings.get("phone_deck_mode") or "Music")
        self.running = False
        self.phones = {}
        self.error = ""
        self._fails = {}          # client ip -> (failed_count, lock_until)
        self._fail_lock = threading.Lock()
        # Pairing codes are per-session and never written to disk.
        try:
            self.settings.pop("phone_deck_code", None)
        except Exception:
            pass

    def _new_code(self) -> str:
        return f"{secrets.randbelow(1_000_000):06d}"

    MAX_FAILS = 5
    LOCK_SECONDS = 60
    ACTIONS = {"prev", "toggle", "next", "click", "rclick", "move", "app",
               "volup", "voldown", "mute", "screenshot", "lock", "sleep"}
    APPS = {"notepad", "explorer", "calc", "browser", "terminal", "settings"}

    def _code_ok(self, code: str) -> bool:
        return bool(code) and hmac.compare_digest(str(code), self.code)

    def _locked(self, ip: str) -> bool:
        with self._fail_lock:
            rec = self._fails.get(ip)
            if not rec:
                return False
            fails, until = rec
            if until and time.time() < until:
                return True
            if until and time.time() >= until:
                self._fails.pop(ip, None)
            return False

    def _fail(self, ip: str):
        with self._fail_lock:
            now = time.time()
            fails, until = self._fails.get(ip, (0, 0.0))
            fails += 1
            if fails >= self.MAX_FAILS:
                until = now + self.LOCK_SECONDS
                fails = 0
                try:
                    win_utils.log(f"Phone Deck: too many failed pairing attempts from {ip}; locked for {self.LOCK_SECONDS}s")
                except Exception:
                    pass
            self._fails[ip] = (fails, until)
            if len(self._fails) > 128:
                self._fails = {k: v for k, v in self._fails.items() if v[1] and v[1] > now}

    def _succeed(self, ip: str):
        with self._fail_lock:
            self._fails.pop(ip, None)

    def _authorize(self, handler, code: str) -> bool:
        ip = handler.client_address[0]
        if self._locked(ip):
            handler._send({"ok": False, "reason": "Too many attempts - try again later"}, status=429)
            return False
        if not self._code_ok(code):
            self._fail(ip)
            handler._send({"ok": False, "reason": "Wrong pairing code"}, status=401)
            return False
        self._succeed(ip)
        return True

    def ip(self) -> str:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.2)
            try:
                s.connect(("8.8.8.8", 80))
                return s.getsockname()[0]
            finally:
                s.close()
        except Exception:
            try:
                return socket.gethostbyname(socket.gethostname())
            except Exception:
                return "127.0.0.1"

    def url(self) -> str:
        return f"http://{self.ip()}:{self.port}/"

    def start(self) -> bool:
        if self.running:
            return True
        svc = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _send(self, data, ctype="application/json", status=200):
                body = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                if ctype.startswith("text/html"):
                    self.send_header(
                        "Content-Security-Policy",
                        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                        "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
                        "frame-ancestors 'none'")
                else:
                    self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except Exception:
                    pass

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                if path == "/api/state":
                    from urllib.parse import urlparse, parse_qs
                    q = parse_qs(urlparse(self.path).query)
                    code = (q.get("code") or [""])[0]
                    if not svc._authorize(self, code):
                        return
                    svc.phones[self.client_address[0]] = time.time()
                    svc.phones = {k: v for k, v in svc.phones.items() if time.time() - v < 20}
                    st = svc.state_cb() if callable(svc.state_cb) else {}
                    self._send({"ok": True, "mode": svc.mode, "phones": max(1, len(svc.phones)),
                                "title": st.get("title", ""), "artist": st.get("artist", "")})
                    return
                if path == "/api/action":
                    # Actions must never be triggerable by a simple GET / <img> tag.
                    self._send({"ok": False, "error": "POST required"}, status=405)
                    return
                if path in ("/", "/index.html"):
                    self._send(_PHONE_HTML.encode("utf-8"), "text/html; charset=utf-8")
                    return
                self._send({"ok": False}, status=404)

            def do_POST(self):
                path = self.path.split("?", 1)[0]
                if path != "/api/action":
                    self._send({"ok": False}, status=404)
                    return
                ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                origin = (self.headers.get("Origin") or "").strip()
                host = (self.headers.get("Host") or "").strip()
                if ctype != "application/json":
                    self._send({"ok": False, "error": "json required"}, status=415)
                    return
                if origin and host and origin != f"http://{host}":
                    self._send({"ok": False, "error": "cross-origin denied"}, status=403)
                    return
                if (self.headers.get("X-WinNotch") or "").strip() != "1":
                    self._send({"ok": False, "error": "missing header"}, status=403)
                    return
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except Exception:
                    n = -1
                if n < 0 or n > 4096:
                    self._send({"ok": False, "error": "body too large"}, status=413)
                    return
                try:
                    payload = json.loads(self.rfile.read(n).decode("utf-8"))
                    if not isinstance(payload, dict):
                        payload = {}
                except Exception:
                    payload = {}
                if not svc._authorize(self, str(payload.get("code", ""))):
                    return
                act = str(payload.get("action", ""))
                value = payload.get("value")
                if act not in svc.ACTIONS:
                    self._send({"ok": False, "error": "unknown action"}, status=400)
                    return
                if act == "app" and str(value or "") not in svc.APPS:
                    self._send({"ok": False, "error": "unknown app"}, status=400)
                    return
                if act == "move":
                    if not isinstance(value, dict):
                        self._send({"ok": False, "error": "bad value"}, status=400)
                        return
                    try:
                        dx = float(value.get("dx", 0.0)); dy = float(value.get("dy", 0.0))
                    except Exception:
                        self._send({"ok": False, "error": "bad value"}, status=400)
                        return
                    if not (math.isfinite(dx) and math.isfinite(dy)) or abs(dx) > 500 or abs(dy) > 500:
                        self._send({"ok": False, "error": "bad value"}, status=400)
                        return
                    value = {"dx": dx, "dy": dy}
                svc.phones[self.client_address[0]] = time.time()
                svc.phones = {k: v for k, v in svc.phones.items() if time.time() - v < 20}
                svc.action.emit(act, value)
                self._send({"ok": True})

        try:
            # Fresh pairing code for every session; bind to the LAN address only
            # (or loopback when there is no LAN), not every interface.
            self.code = self._new_code()
            with self._fail_lock:
                self._fails.clear()
            bind_host = self.ip()
            if not bind_host or bind_host == "0.0.0.0":
                bind_host = "127.0.0.1"
            self.server = ThreadingHTTPServer((bind_host, self.port), Handler)
            self.server.daemon_threads = True
            self.thread = threading.Thread(target=self.server.serve_forever, name="WinNotchPhoneDeck", daemon=True)
            self.thread.start()
            self.running = True
            self.error = ""
            try:
                self.settings.pop("phone_deck_code", None)
            except Exception:
                pass
            self.changed.emit()
            return True
        except Exception as e:
            self.error = f"Could not start Phone Deck: {e}"
            self.running = False
            try:
                self.server = None
            except Exception:
                pass
            self.changed.emit()
            return False

    def stop(self):
        if self.server is not None:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
        self.server = None
        self.running = False
        self.error = ""
        self.changed.emit()

    def set_running(self, on: bool) -> bool:
        return self.start() if on else (self.stop() or True)

    def refresh(self):
        self.code = self._new_code()
        with self._fail_lock:
            self._fails.clear()
        try:
            self.settings.pop("phone_deck_code", None)
        except Exception:
            pass
        self.changed.emit()

    def set_mode(self, mode: str):
        self.mode = mode
        try:
            self.settings["phone_deck_mode"] = mode
            self.save_cb()
        except Exception:
            pass
        self.changed.emit()


# ====================================================================== GitHub contributions
class GitHubService(QObject):
    loaded = Signal(str, int, dict)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cache = {}

    def key(self, user: str, year: int) -> str:
        return f"{user.lower()}:{year}"

    def fetch(self, user: str, year: int):
        user = (user or "").strip().lstrip("@")
        if not user:
            self.failed.emit("Set a GitHub username first")
            return
        k = self.key(user, year)
        if k in self.cache:
            self.loaded.emit(user, year, self.cache[k])
            return

        def work():
            try:
                req = _requests()
                if req is None:
                    raise RuntimeError("requests is not installed")
                data = None
                try:
                    r = req.get(f"https://github-contributions-api.jogruber.de/v4/{user}", params={"y": str(year)}, timeout=15)
                    if r.status_code == 200:
                        data = r.json()
                except Exception:
                    data = None
                if not data:
                    # Fallback: GitHub's public contributions SVG/HTML fragment.
                    r = req.get(f"https://github.com/users/{user}/contributions",
                                params={"from": f"{year}-01-01", "to": f"{year}-12-31"},
                                headers={"User-Agent": "WinNotch"}, timeout=15)
                    r.raise_for_status()
                    data = self._parse_html(r.text, year)
                total = int(data.get("total", {}).get(str(year), 0) if isinstance(data.get("total"), dict)
                            else data.get("total", 0) or 0)
                contribs = data.get("contributions") or []
                self.cache[k] = {"total": total, "contributions": contribs}
                self.loaded.emit(user, year, self.cache[k])
            except Exception as e:
                self.failed.emit(f"GitHub sync failed: {e}")

        _run_thread(work)

    @staticmethod
    def _parse_html(html: str, year: int) -> dict:
        out = []
        for m in re.finditer(r'<td[^>]*data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-level="(\d)"', html):
            out.append({"date": m.group(1), "count": int(m.group(2)), "level": int(m.group(2))})
        # parse counts from tool-tip / aria-label if present
        counts = {}
        for m in re.finditer(r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*?aria-label="([^"]*)"', html):
            mm = re.search(r"(\d+)\s+contribution", m.group(2))
            counts[m.group(1)] = int(mm.group(1)) if mm else 0
        for c in out:
            c["count"] = counts.get(c["date"], c["count"] if c["count"] > 4 else 0)
        total = sum(c["count"] for c in out)
        return {"total": {str(year): total}, "contributions": out}


# ====================================================================== AI usage scanner
_CLAUDE_PRICING = (0.000003, 0.000015)  # rough $ / token; corrected by explicit cost fields


class AIUsageService(QObject):
    scanned = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scanning = False
        self.last_scan = 0.0

    @staticmethod
    def installed_tools() -> list[str]:
        out = []
        for name, exe in (("Claude", "claude"), ("ChatGPT", "codex"), ("Gemini", "gemini")):
            if shutil.which(exe):
                out.append(name)
        if not out:
            for name, rel in (("Claude", ".claude"), ("ChatGPT", ".codex"), ("Gemini", ".gemini")):
                if (Path.home() / rel).exists():
                    out.append(name)
        return out

    def scan(self):
        if self.scanning:
            return
        self.scanning = True

        def work():
            try:
                data = self._scan()
            except Exception as e:
                win_utils.log(f"ai usage scan failed: {e!r}")
                data = {"records": [], "today": [0, 0.0], "week": [0, 0.0], "all": [0, 0.0],
                        "models": [], "scanned_at": time.time(), "error": str(e)}
            self.scanning = False
            self.last_scan = time.time()
            self.scanned.emit(data)

        _run_thread(work)

    @staticmethod
    def _scan() -> dict:
        home = Path.home()
        now = _dt.datetime.now().astimezone()
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = day_start - _dt.timedelta(days=6)
        records = []
        seen_paths = set()

        def walk_jsonl(root: Path, limit=120, max_bytes=6_000_000):
            if not root.exists():
                return []
            files = []
            try:
                for p in root.rglob("*.jsonl"):
                    try:
                        st = p.stat()
                        if st.st_size > 0:
                            files.append((st.st_mtime, p))
                    except Exception:
                        pass
            except Exception:
                pass
            files.sort(reverse=True)
            out = []
            for _, p in files[:limit]:
                key = str(p).lower()
                if key in seen_paths:
                    continue
                seen_paths.add(key)
                try:
                    with open(p, "rb") as f:
                        if p.stat().st_size > max_bytes:
                            f.seek(-max_bytes, os.SEEK_END)
                            f.readline()
                        raw = f.read()
                    for line in raw.splitlines():
                        line = line.strip()
                        if not line or b"usage" not in line and b"token" not in line:
                            continue
                        try:
                            obj = json.loads(line.decode("utf-8", "ignore"))
                        except Exception:
                            continue
                        out.append(obj)
                except Exception:
                    continue
            return out

        def num(x):
            try:
                return int(x or 0)
            except Exception:
                return 0

        def add_record(ts, model, tin, tout, tcache=0, cost=None, source=""):
            tokens = tin + tout + tcache
            if tokens <= 0:
                return
            if cost is None:
                cost = tin * _CLAUDE_PRICING[0] + tout * _CLAUDE_PRICING[1] + tcache * 0.0000003
            records.append({"ts": ts, "model": model or "unknown", "tokens": tokens,
                            "tin": tin, "tout": tout, "cost": float(cost), "source": source})

        def parse_ts(v):
            try:
                if isinstance(v, (int, float)):
                    return float(v) / (1000.0 if v > 1e12 else 1.0)
                if isinstance(v, str):
                    s = v.replace("Z", "+00:00")
                    d = _dt.datetime.fromisoformat(s)
                    if d.tzinfo is None:
                        d = d.replace(tzinfo=_dt.datetime.now().astimezone().tzinfo)
                    return d.timestamp()
            except Exception:
                pass
            return 0.0

        # ---- Claude Code: ~/.claude/projects/**/*.jsonl
        claude_root = home / ".claude" / "projects"
        for obj in walk_jsonl(claude_root, limit=80):
            msg = obj.get("message") if isinstance(obj.get("message"), dict) else obj
            usage = None
            if isinstance(msg, dict):
                usage = msg.get("usage")
            if not isinstance(usage, dict):
                continue
            model = (msg.get("model") if isinstance(msg, dict) else "") or obj.get("model") or "claude"
            tin = num(usage.get("input_tokens")) + num(usage.get("cache_creation_input_tokens"))
            tout = num(usage.get("output_tokens"))
            tcache = num(usage.get("cache_read_input_tokens"))
            ts = parse_ts(obj.get("timestamp") or obj.get("time") or msg.get("timestamp"))
            if ts <= 0:
                continue
            add_record(ts, str(model), tin, tout, tcache, None, "Claude")

        # ---- Codex / ChatGPT: ~/.codex/sessions/**/*.jsonl
        codex_root = home / ".codex" / "sessions"
        for obj in walk_jsonl(codex_root, limit=60):
            payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else obj
            if not isinstance(payload, dict):
                continue
            usage = payload.get("usage") or payload.get("token_usage") or payload.get("info", {}).get("total_token_usage") if isinstance(payload.get("info"), dict) else payload.get("usage")
            if not isinstance(usage, dict):
                continue
            if payload.get("type") not in ("token_count", "turn_context", None, "response.completed"):
                # still accept anything with real token counts
                pass
            tin = num(usage.get("input_tokens") or usage.get("prompt_tokens"))
            tout = num(usage.get("output_tokens") or usage.get("completion_tokens"))
            tcached = num(usage.get("cached_input_tokens") or usage.get("cached_tokens"))
            if tin + tout + tcached <= 0:
                continue
            ts = parse_ts(obj.get("timestamp") or payload.get("timestamp") or payload.get("time"))
            if ts <= 0:
                ts = now.timestamp()
            model = str(payload.get("model") or payload.get("model_name") or "codex")
            add_record(ts, model, max(0, tin - tcached) + tcached, tout, 0, None, "ChatGPT")

        # ---- Gemini CLI: ~/.gemini/**/*.json(l)
        gem_root = home / ".gemini"
        if gem_root.exists():
            try:
                for p in list(gem_root.rglob("*.json"))[:40] + list(gem_root.rglob("*.jsonl"))[:30]:
                    key = str(p).lower()
                    if key in seen_paths:
                        continue
                    seen_paths.add(key)
                    try:
                        if p.stat().st_size > 4_000_000:
                            continue
                        text = p.read_text(encoding="utf-8", errors="ignore")
                        objs = [json.loads(x) for x in text.splitlines() if x.strip().startswith("{")] if p.suffix == ".jsonl" else [json.loads(text)]
                    except Exception:
                        continue
                    for obj in objs[:300]:
                        if not isinstance(obj, dict):
                            continue
                        usage = obj.get("usage") or obj.get("usageMetadata") or obj.get("tokens")
                        if isinstance(usage, dict):
                            tin = num(usage.get("promptTokenCount") or usage.get("prompt_tokens") or usage.get("input_tokens") or usage.get("input"))
                            tout = num(usage.get("candidatesTokenCount") or usage.get("completion_tokens") or usage.get("output_tokens") or usage.get("output"))
                            if tin + tout > 0:
                                ts = parse_ts(obj.get("timestamp") or obj.get("startTime") or obj.get("time")) or now.timestamp()
                                add_record(ts, str(obj.get("model") or "gemini"), tin, tout, 0, None, "Gemini")
            except Exception:
                pass

        today_t = today_c = week_t = week_c = all_t = 0
        all_c = 0.0
        agg = {}
        today_s = day_start.timestamp()
        week_s = week_start.timestamp()
        for r in records:
            all_t += r["tokens"]
            all_c += r["cost"]
            if r["ts"] >= today_s:
                today_t += r["tokens"]
                today_c += r["cost"]
            if r["ts"] >= week_s:
                week_t += r["tokens"]
                week_c += r["cost"]
            a = agg.setdefault(r["model"], {"model": r["model"], "tokens": 0, "cost": 0.0})
            a["tokens"] += r["tokens"]
            a["cost"] += r["cost"]
        models = sorted(agg.values(), key=lambda x: x["tokens"], reverse=True)
        return {"records": len(records), "today": [today_t, today_c], "week": [week_t, week_c],
                "all": [all_t, all_c], "models": models, "scanned_at": time.time(),
                "error": ""}


# ====================================================================== AI chat
class AIChatService(QObject):
    reply = Signal(str, str)      # provider, text
    failed = Signal(str, str)     # provider, message

    PROVIDERS = {
        "claude": {"label": "Claude", "model": "claude-sonnet-4-5", "key": "claude"},
        "chatgpt": {"label": "ChatGPT", "model": "gpt-4o-mini", "key": "openai"},
        "gemini": {"label": "Gemini", "model": "gemini-2.0-flash", "key": "gemini"},
        "freebuff": {"label": "Freebuff", "model": "llama3.2", "key": "ollama"},
    }

    def __init__(self, settings: dict, save_cb, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.save_cb = save_cb

    def keys(self) -> dict:
        k = self.settings.get("api_keys")
        return dict(k) if isinstance(k, dict) else {}

    def key_for(self, provider: str) -> str:
        k = self.keys()
        return str(k.get(self.PROVIDERS.get(provider, {}).get("key", provider), "") or "")

    def set_key(self, provider: str, key: str) -> bool:
        keys = self.keys()
        keys[self.PROVIDERS.get(provider, {}).get("key", provider)] = (key or "").strip()
        self.settings["api_keys"] = keys
        try:
            return self.save_cb() is not False
        except Exception:
            return False

    def _scrub(self, text: str) -> str:
        """Remove any known API key or token-like value from error text."""
        out = str(text or "")
        for key in self.keys().values():
            if isinstance(key, str) and len(key) >= 6:
                out = out.replace(key, "***")
        out = re.sub(r"(?i)(key=)[^&\s'\"<>]+", r"\1***", out)
        out = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+", r"\1***", out)
        return out

    def send(self, provider: str, prompt: str, history=None, image_path: str = ""):
        provider = provider if provider in self.PROVIDERS else "claude"
        history = history or []

        def work():
            try:
                text = self._dispatch(provider, prompt, history, image_path)
                self.reply.emit(provider, text)
            except Exception as e:
                self.failed.emit(provider, self._scrub(str(e)))
            finally:
                # The provider is done with the screenshot (success, failure or
                # cancelled UI request) - remove the temporary file safely.
                if image_path:
                    cleanup_ai_screenshot(image_path)

        try:
            _run_thread(work)
        except Exception as e:
            if image_path:
                cleanup_ai_screenshot(image_path)
            self.failed.emit(provider, self._scrub(str(e)))

    def _dispatch(self, provider: str, prompt: str, history, image_path: str) -> str:
        key = self.key_for(provider)
        req = _requests()
        if provider == "freebuff":
            # Try a local Ollama server first (the free/local option).
            try:
                if req is None:
                    raise RuntimeError("requests unavailable")
                r = req.get("http://127.0.0.1:11434/api/tags", timeout=2)
                models = [m.get("name") for m in r.json().get("models", [])] if r.ok else []
                if models:
                    model = self.settings.get("ollama_model") or models[0]
                    rr = req.post("http://127.0.0.1:11434/api/chat", json={
                        "model": model, "stream": False,
                        "messages": [{"role": "user", "content": prompt}],
                    }, timeout=90)
                    rr.raise_for_status()
                    return rr.json().get("message", {}).get("content", "").strip()
            except Exception as e:
                raise RuntimeError(f"No local Ollama model answered ({e}). Start Ollama or pick another provider.")
            claude = shutil.which("claude")
            if claude:
                return self._run_cli([claude, "-p", prompt])
            raise RuntimeError("Freebuff needs Ollama running locally or the Claude CLI installed. Pick Claude/ChatGPT/Gemini with Connect instead.")

        if not key:
            # CLI fallback before giving up
            exe = shutil.which({"claude": "claude", "chatgpt": "codex", "gemini": "gemini"}.get(provider, ""))
            if exe and provider in ("claude", "gemini"):
                args = [exe, "-p", prompt] if provider in ("claude", "gemini") else [exe, prompt]
                return self._run_cli(args)
            raise RuntimeError(f"No {self.PROVIDERS[provider]['label']} API key yet. Click Connect to add one, or install its CLI.")
        if req is None:
            raise RuntimeError("requests is not installed")
        model = self.settings.get(f"{provider}_model") or self.PROVIDERS[provider]["model"]
        img_b64 = ""
        if image_path and os.path.isfile(image_path):
            import base64
            try:
                with open(image_path, "rb") as f:
                    img_b64 = base64.b64encode(f.read()).decode("ascii")
            except Exception:
                img_b64 = ""

        if provider == "claude":
            msgs = []
            for role, text in history[-10:]:
                msgs.append({"role": "assistant" if role == "assistant" else "user",
                             "content": [{"type": "text", "text": text}]})
            content = []
            if img_b64:
                content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_b64}})
            content.append({"type": "text", "text": prompt})
            msgs.append({"role": "user", "content": content})
            r = req.post("https://api.anthropic.com/v1/messages",
                         headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                         json={"model": model, "max_tokens": 900, "messages": msgs}, timeout=60)
            data = r.json()
            if not r.ok:
                raise RuntimeError(data.get("error", {}).get("message") or f"HTTP {r.status_code}")
            return "\n".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict)).strip()

        if provider == "chatgpt":
            msgs = [{"role": role, "content": text} for role, text in history[-10:]]
            if img_b64:
                content = [{"type": "text", "text": prompt},
                           {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}}]
                msgs.append({"role": "user", "content": content})
            else:
                msgs.append({"role": "user", "content": prompt})
            r = req.post("https://api.openai.com/v1/chat/completions",
                         headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                         json={"model": model, "messages": msgs, "max_tokens": 900}, timeout=60)
            data = r.json()
            if not r.ok:
                raise RuntimeError(data.get("error", {}).get("message") or f"HTTP {r.status_code}")
            return data["choices"][0]["message"]["content"].strip()

        # gemini
        parts = [{"text": prompt}]
        if img_b64:
            parts.insert(0, {"inline_data": {"mime_type": "image/png", "data": img_b64}})
        contents = []
        for role, text in history[-10:]:
            contents.append({"role": "model" if role == "assistant" else "user", "parts": [{"text": text}]})
        contents.append({"role": "user", "parts": parts})
        r = req.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                     headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                     json={"contents": contents}, timeout=60)
        data = r.json()
        if not r.ok:
            raise RuntimeError(data.get("error", {}).get("message") or f"HTTP {r.status_code}")
        cands = data.get("candidates") or []
        if not cands:
            return "(no reply)"
        parts_out = cands[0].get("content", {}).get("parts", [])
        return "\n".join(p.get("text", "") for p in parts_out).strip()

    @staticmethod
    def _run_cli(args) -> str:
        try:
            out = subprocess.run(args, capture_output=True, timeout=90, creationflags=CREATE_NO_WINDOW)
            text = _decode(out.stdout).strip() or _decode(out.stderr).strip()
            if not text:
                raise RuntimeError("CLI returned no output")
            return text[-6000:]
        except FileNotFoundError:
            raise RuntimeError("CLI not found")

    @staticmethod
    def capture_screen(path: str) -> bool:
        try:
            from PIL import ImageGrab
            im = ImageGrab.grab()
            w, h = im.size
            if w > 1280:
                im = im.resize((1280, int(h * 1280 / w)), resample=1)
            im.convert("RGB").save(path, "PNG")
            return os.path.isfile(path)
        except Exception as e:
            win_utils.log(f"AI screen capture failed: {e!r}")
            return False


# ====================================================================== Discord local RPC + deep links
class DiscordRPC:
    """Minimal Discord local IPC client (named pipe frames), ported from OpenPixel."""

    def __init__(self):
        self.pipe = None
        self.nonce = 0
        self.lock = threading.Lock()
        self.connected = False
        self.client_id = ""
        self.last_error = ""

    @staticmethod
    def _open_pipe():
        for i in range(10):
            path = rf"\\.\pipe\discord-ipc-{i}"
            try:
                fd = os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
                return fd
            except OSError:
                continue
        return None

    def _send(self, opcode: int, payload: dict):
        raw = json.dumps(payload).encode("utf-8")
        hdr = struct.pack("<II", opcode, len(raw))
        os.write(self.pipe, hdr + raw)

    def _read_exact(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            chunk = os.read(self.pipe, n - len(out))
            if not chunk:
                break
            out += chunk
        return out

    def _recv(self):
        hdr = self._read_exact(8)
        if len(hdr) < 8:
            return None, None
        op, ln = struct.unpack("<II", hdr)
        raw = self._read_exact(ln)
        try:
            return op, json.loads(raw.decode("utf-8", "ignore"))
        except Exception:
            return op, None

    def connect(self, client_id: str) -> bool:
        self.close()
        client_id = (client_id or "").strip()
        if not client_id:
            self.last_error = "Add your Discord application Client ID first"
            return False
        try:
            self.pipe = self._open_pipe()
            if self.pipe is None:
                self.last_error = "Discord desktop app is not running"
                return False
            self.client_id = client_id
            self._send(0, {"v": 1, "client_id": client_id})
            # READY dispatch frame (may need to read a couple frames)
            for _ in range(4):
                op, payload = self._recv()
                if payload and payload.get("evt") == "READY":
                    self.connected = True
                    self.last_error = ""
                    return True
                if payload and payload.get("evt") == "ERROR":
                    self.last_error = payload.get("data", {}).get("message", "Discord rejected the Client ID")
                    self.close()
                    return False
            self.last_error = "Discord did not answer the handshake"
            self.close()
            return False
        except Exception as e:
            self.last_error = f"Discord IPC error: {e}"
            self.close()
            return False

    def authorize(self, token: str) -> bool:
        if not self.connected or not token:
            return False
        try:
            with self.lock:
                self.nonce += 1
                n = self.nonce
                self._send(1, {"cmd": "AUTHENTICATE", "args": {"access_token": token}, "nonce": str(n)})
                resp = None
                for _ in range(8):
                    op, payload = self._recv()
                    if payload is None:
                        break
                    if payload.get("evt") == "ERROR":
                        self.last_error = payload.get("data", {}).get("message", "Authentication failed")
                        return False
                    if str(payload.get("nonce", "")) == str(n):
                        resp = payload
                        break
                if resp and resp.get("evt") in (None, "READY"):
                    return True
                self.last_error = self.last_error or "No authentication answer from Discord"
                return False
        except Exception as e:
            self.last_error = f"Discord auth error: {e}"
            return False

    def command(self, cmd: str, args=None):
        if not self.connected:
            return {"evt": "ERROR", "data": {"message": "Discord is not connected"}}
        try:
            with self.lock:
                self.nonce += 1
                n = self.nonce
                payload = {"cmd": cmd, "nonce": str(n)}
                if args is not None:
                    payload["args"] = args
                self._send(1, payload)
                for _ in range(16):
                    op, resp = self._recv()
                    if resp is None:
                        break
                    if str(resp.get("nonce", "")) == str(n):
                        return resp
                return {"evt": "ERROR", "data": {"message": "No response from Discord"}}
        except Exception as e:
            self.last_error = str(e)
            return {"evt": "ERROR", "data": {"message": str(e)}}

    def close(self):
        try:
            if self.pipe is not None:
                os.close(self.pipe)
        except Exception:
            pass
        self.pipe = None
        self.connected = False


class DiscordService(QObject):
    changed = Signal()

    def __init__(self, settings: dict, save_cb, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.save_cb = save_cb
        self.rpc = DiscordRPC()
        self.connected = False
        self.authed = False
        self.in_voice = False
        self.self_mute = False
        self.self_deaf = False
        self.ptt = False
        self.krisp = True
        self.output_volume = 100
        self.channels = []
        self.channel_name = ""
        self.error = ""
        self.status = "Voice, from the notch"

    def client_id(self) -> str:
        return str(self.settings.get("discord_client_id") or "")

    def token(self) -> str:
        return str(self.settings.get("discord_access_token") or "")

    def configure(self, client_id: str, token: str = ""):
        self.settings["discord_client_id"] = (client_id or "").strip()
        self.settings["discord_access_token"] = (token or "").strip()
        try:
            self.save_cb()
        except Exception:
            pass

    def save_channels(self, channels: list):
        self.settings["discord_channels"] = channels[:8]
        try:
            self.save_cb()
        except Exception:
            pass
        self.channels = list(channels[:8])

    def load_channels(self):
        raw = self.settings.get("discord_channels")
        self.channels = [c for c in raw if isinstance(c, dict) and c.get("name")] if isinstance(raw, list) else []

    def connect(self):
        self.load_channels()
        if not self.client_id():
            self.error = "Add your Discord app Client ID to enable voice controls"
            self.connected = False
            self.status = "Voice, from the notch"
            self.changed.emit()
            return False
        ok = self.rpc.connect(self.client_id())
        self.connected = ok
        self.authed = False
        if ok and self.token():
            self.authed = self.rpc.authorize(self.token())
            if self.authed:
                self._sync_from_discord()
        self.error = self.rpc.last_error if not ok or (self.token() and not self.authed) else ""
        self.status = self._status_text()
        self.changed.emit()
        return ok

    def _status_text(self) -> str:
        if self.connected and self.authed:
            return "In a voice channel" if self.in_voice else "Connected"
        if self.connected:
            return "Connected to Discord — add an access token for voice control"
        return "Voice, from the notch"

    def _sync_from_discord(self):
        try:
            r = self.rpc.command("GET_VOICE_SETTINGS")
            d = r.get("data") or {}
            if isinstance(d, dict):
                self.self_mute = bool(d.get("mute", self.self_mute))
                self.self_deaf = bool(d.get("deaf", self.self_deaf))
                mode = str(d.get("mode", "")).lower()
                self.ptt = "push" in mode
                if "noise_suppression" in d:
                    self.krisp = bool(d.get("noise_suppression"))
                if isinstance(d.get("output"), dict):
                    vol = d["output"].get("volume")
                    if isinstance(vol, (int, float)):
                        self.output_volume = int(max(0, min(200, round(vol / 2 if vol > 100 else vol))))
            r = self.rpc.command("GET_SELECTED_VOICE_CHANNEL")
            d = r.get("data") or {}
            if isinstance(d, dict) and d.get("id"):
                self.in_voice = True
                self.channel_name = str(d.get("name") or "Voice")
            else:
                self.in_voice = False
                self.channel_name = ""
            # Load quick-join channels when the app knows about guilds.
            if not self.channels:
                guilds = self.rpc.command("GET_GUILDS").get("data") or []
                found = []
                for g in (guilds or [])[:3]:
                    gid = g.get("id")
                    chans = self.rpc.command("GET_CHANNELS", {"guild_id": gid}).get("data") or []
                    for c in chans:
                        if isinstance(c, dict) and (c.get("type") == 2 or c.get("type") == "2") and c.get("name"):
                            found.append({"id": str(c.get("id")), "name": str(c.get("name")),
                                          "guild": str(g.get("name") or "")})
                            if len(found) >= 8:
                                break
                    if len(found) >= 8:
                        break
                if found:
                    self.save_channels(found)
        except Exception as e:
            win_utils.log(f"discord sync failed: {e!r}")

    def disconnect(self):
        self.rpc.close()
        self.connected = False
        self.authed = False
        self.in_voice = False
        self.channel_name = ""
        self.status = self._status_text()
        self.error = ""
        self.changed.emit()

    def toggle_mute(self) -> bool:
        self.self_mute = not self.self_mute
        self._push_voice(mute=self.self_mute, deaf=self.self_deaf)
        return self.self_mute

    def toggle_deafen(self) -> bool:
        self.self_deaf = not self.self_deaf
        self._push_voice(mute=self.self_mute, deaf=self.self_deaf)
        return self.self_deaf

    def toggle_ptt(self) -> bool:
        self.ptt = not self.ptt
        if self.connected and self.authed:
            self.rpc.command("SET_VOICE_SETTINGS", {"mode": {"type": "PUSH_TO_TALK" if self.ptt else "VOICE_ACTIVITY"}})
        self.changed.emit()
        return self.ptt

    def toggle_krisp(self) -> bool:
        self.krisp = not self.krisp
        if self.connected and self.authed:
            self.rpc.command("SET_VOICE_SETTINGS", {"noise_suppression": self.krisp})
        self.changed.emit()
        return self.krisp

    def adjust_volume(self, delta: int):
        self.output_volume = max(0, min(200, self.output_volume + delta))
        if self.connected and self.authed:
            self.rpc.command("SET_VOICE_SETTINGS", {"output": {"volume": self.output_volume}})
        self.changed.emit()

    def leave_voice(self):
        if self.connected and self.authed:
            self.rpc.command("SELECT_VOICE_CHANNEL", {"channel_id": None})
        self.in_voice = False
        self.channel_name = ""
        self.changed.emit()

    def join_voice(self, channel_id: str) -> bool:
        if self.connected and self.authed and channel_id:
            r = self.rpc.command("SELECT_VOICE_CHANNEL", {"channel_id": str(channel_id), "force": True})
            if r.get("evt") != "ERROR":
                self.in_voice = True
                self.changed.emit()
                return True
            self.error = str((r.get("data") or {}).get("message", "Could not join voice channel"))
            self.changed.emit()
            return False
        # Fallback: deep link opens the channel in the Discord app.
        self.open_discord(channel_id, "")
        return False

    def open_discord(self, channel_id: str = "", guild_id: str = ""):
        try:
            if channel_id and guild_id:
                os.startfile(f"discord://-/channels/{guild_id}/{channel_id}")
            else:
                os.startfile("discord://-/channels/@me")
            return True
        except Exception:
            try:
                webbrowser.open("https://discord.com/channels/@me")
                return True
            except Exception:
                return False


# ====================================================================== memory / storage optimizer
class MemoryService:
    @staticmethod
    def _empty_working_set(pid: int) -> bool:
        try:
            PROCESS_QUERY_INFORMATION = 0x0400
            PROCESS_SET_QUOTA = 0x0100
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_SET_QUOTA, False, int(pid))
            if not h:
                return False
            try:
                psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
                psapi.EmptyWorkingSet.restype = wintypes.BOOL
                return bool(psapi.EmptyWorkingSet(h))
            finally:
                k32.CloseHandle(h)
        except Exception:
            return False

    @classmethod
    def top_apps(cls, limit=3):
        import psutil
        groups = {}
        for p in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                info = p.info
                name = info.get("name") or f"PID {info.get('pid')}"
                mem = info.get("memory_info")
                rss = int(getattr(mem, "rss", 0) or 0) if mem else 0
                if rss <= 0:
                    continue
                g = groups.setdefault(name, {"name": name, "pids": [], "memory": 0})
                g["pids"].append(int(info["pid"]))
                g["memory"] += rss
            except Exception:
                continue
        rows = sorted(groups.values(), key=lambda x: x["memory"], reverse=True)[:limit]
        for r in rows:
            r["count"] = len(r["pids"])
            r["label"] = f"{r['name']} ({r['count']})" if r["count"] > 1 else r["name"]
        return rows

    @classmethod
    def trim_pids(cls, pids) -> int:
        ok = 0
        for pid in pids or []:
            if int(pid) == os.getpid():
                continue
            if cls._empty_working_set(int(pid)):
                ok += 1
        return ok

    @classmethod
    def clean_ram(cls, deep=False) -> tuple[int, int]:
        """Returns (processes trimmed, approximate bytes freed)."""
        import gc
        import psutil
        before = psutil.virtual_memory().available
        gc.collect()
        trimmed = 0
        me = os.getpid()
        for p in psutil.process_iter(["pid"]):
            try:
                pid = int(p.info["pid"])
                if pid == me or pid <= 4:
                    continue
                if cls._empty_working_set(pid):
                    trimmed += 1
            except Exception:
                continue
        if deep:
            for _ in range(2):
                gc.collect()
        after = psutil.virtual_memory().available
        return trimmed, max(0, after - before)

    @staticmethod
    def _temp_roots():
        la = os.environ.get("LOCALAPPDATA", "")
        roots = []
        for p in (tempfile.gettempdir(),
                  os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Temp"),
                  os.path.join(la, "D3DSCache") if la else "",
                  os.path.join(la, "NVIDIA", "DXCache") if la else "",
                  os.path.join(la, "Microsoft", "Windows", "Explorer") if la else ""):
            if p and os.path.isdir(p) and p not in roots:
                roots.append(p)
        return roots

    @classmethod
    def scan_storage(cls) -> dict:
        total, count = 0, 0
        for root in cls._temp_roots():
            for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None):
                if os.path.basename(dirpath).lower() == "explorer":
                    filenames = [f for f in filenames if "thumbcache" in f.lower()]
                for fn in filenames:
                    try:
                        p = os.path.join(dirpath, fn)
                        st = os.stat(p)
                        if not os.path.islink(p):
                            total += st.st_size
                            count += 1
                    except Exception:
                        continue
        try:
            free = shutil.disk_usage(os.path.expanduser("~")).free
        except Exception:
            free = 0
        return {"bytes": total, "files": count, "free": free}

    @classmethod
    def clean_temp(cls) -> tuple[int, int]:
        freed, removed = 0, 0
        roots = cls._temp_roots()
        now = time.time()
        for root in roots:
            for dirpath, dirnames, filenames in os.walk(root, topdown=False, onerror=lambda e: None):
                is_explorer = os.path.basename(dirpath).lower() == "explorer"
                for fn in filenames:
                    if is_explorer and "thumbcache" not in fn.lower():
                        continue
                    p = os.path.join(dirpath, fn)
                    try:
                        st = os.stat(p)
                        if time.time() - st.st_mtime < 30:
                            continue
                        size = st.st_size
                        os.remove(p)
                        freed += size
                        removed += 1
                    except Exception:
                        continue
                if dirpath != root:
                    try:
                        os.rmdir(dirpath)
                    except Exception:
                        pass
        return freed, removed


# ====================================================================== wallpapers
class WallpaperService(QObject):
    changed = Signal()

    FIT_STYLES = {
        "Fill": (10, "0"), "Fit": (6, "0"), "Span": (22, "0"),
        "Center": (0, "0"), "Tile": (0, "1"),
    }

    def __init__(self, settings: dict, save_cb, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.save_cb = save_cb
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.next_wallpaper)
        self._configure_timer()

    def folder(self) -> str:
        folder = str(self.settings.get("wallpaper_dir") or "")
        if not folder:
            folder = str(Path.home() / "Pictures" / "Wallpapers")
            self.settings["wallpaper_dir"] = folder
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        return folder

    def set_folder(self, folder: str):
        self.settings["wallpaper_dir"] = folder
        self._persist()
        self.changed.emit()

    def images(self) -> list[str]:
        exts = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
        out = []
        try:
            for p in sorted(Path(self.folder()).iterdir(), key=lambda x: x.name.lower()):
                if p.is_file() and p.suffix.lower() in exts:
                    out.append(str(p))
        except Exception:
            pass
        return out

    def current_index(self, imgs=None) -> int:
        cur = str(self.settings.get("wallpaper_current") or "")
        imgs = imgs if imgs is not None else self.images()
        try:
            return imgs.index(cur)
        except ValueError:
            return 0

    def next_wallpaper(self):
        imgs = self.images()
        if not imgs:
            return
        idx = (self.current_index(imgs) + 1) % len(imgs)
        self.apply(imgs[idx])

    def apply(self, path: str) -> bool:
        try:
            import winreg
            style_name = str(self.settings.get("wallpaper_fit") or "Fill")
            if style_name not in self.FIT_STYLES:
                style_name = "Fill"
            ws, tw = self.FIT_STYLES[style_name]
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "WallpaperStyle", 0, winreg.REG_SZ, str(ws))
                winreg.SetValueEx(k, "TileWallpaper", 0, winreg.REG_SZ, tw)
            ok = ctypes.windll.user32.SystemParametersInfoW(20, 0, str(path), 3)
            if ok:
                self.settings["wallpaper_current"] = str(path)
                self._persist()
                self.changed.emit()
                return True
        except Exception as e:
            win_utils.log(f"set wallpaper failed: {e!r}")
        return False

    def set_fit(self, name: str):
        if name in self.FIT_STYLES:
            self.settings["wallpaper_fit"] = name
            self._persist()
            self.changed.emit()

    def set_rotation(self, label: str):
        self.settings["wallpaper_rotation"] = label
        self._persist()
        self._configure_timer()
        self.changed.emit()

    def _persist(self):
        try:
            self.save_cb()
        except Exception:
            pass

    def _configure_timer(self):
        label = str(self.settings.get("wallpaper_rotation") or "Off")
        ms = {"15m": 15 * 60_000, "1h": 60 * 60_000, "1d": 24 * 60 * 60_000}.get(label)
        if ms:
            self._timer.start(ms)
        else:
            self._timer.stop()


# ====================================================================== misc launcher helpers
def open_path(path: str) -> bool:
    try:
        os.startfile(path)  # noqa: S606
        return True
    except Exception:
        try:
            subprocess.Popen(["explorer", path])
            return True
        except Exception:
            return False


def reveal_path(path: str) -> bool:
    try:
        if os.path.exists(path):
            subprocess.Popen(["explorer", f"/select,{os.path.normpath(path)}"])
        else:
            parent = os.path.dirname(path)
            if os.path.isdir(parent):
                os.startfile(parent)
        return True
    except Exception:
        return False


def run_shell_command(command: str, cwd: str, shell_mode: str = "cmd") -> tuple[str, str, bool]:
    """Run a terminal command; returns (output, new_cwd, ok). Handles ``cd``."""
    cmd = (command or "").strip()
    if not cmd:
        return "", cwd, True
    try:
        if re.match(r"^(cd|chdir)\s*$", cmd, re.I):
            new_cwd = os.path.expanduser("~")
            return f"{new_cwd}\n", new_cwd, True
        m = re.match(r"^(?:cd|chdir)\s+(?:/d\s+)?(.+)$", cmd, re.I)
        if m:
            target = m.group(1).strip().strip('"').strip("'")
            target = os.path.expandvars(os.path.expanduser(target))
            if not os.path.isabs(target):
                target = os.path.join(cwd, target)
            target = os.path.normpath(target)
            if os.path.isdir(target):
                return "", target, True
            return f"The system cannot find the path specified: {target}\n", cwd, False
        shell = bool(re.search(r"[|&<>]|&&|\|\|", cmd))
        if shell_mode == "ps":
            args = ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd]
        else:
            args = ["cmd", "/d", "/s", "/c", cmd] if not shell else ["cmd", "/d", "/s", "/c", cmd]
        proc = subprocess.run(args, cwd=cwd if os.path.isdir(cwd) else None, capture_output=True,
                              timeout=45, creationflags=CREATE_NO_WINDOW)
        out = _decode(proc.stdout)
        err = _decode(proc.stderr)
        text = out + (("\n" + err) if err and err.strip() else "")
        if not text.strip():
            text = f"(exit code {proc.returncode})\n" if proc.returncode else ""
        return text, cwd, proc.returncode == 0
    except subprocess.TimeoutExpired:
        return "Command timed out after 45 seconds.\n", cwd, False
    except Exception as e:
        return f"Error: {e}\n", cwd, False
