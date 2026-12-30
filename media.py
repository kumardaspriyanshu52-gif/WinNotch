"""Now-playing bridge to the Windows System Media Transport Controls (SMTC).

Runs a private asyncio loop on a daemon thread, polls the current media session
(Spotify, browsers, Media Player, ...) and exposes plain Qt signals to the UI.
"""
from __future__ import annotations

import asyncio
import datetime
import threading
import time

from PySide6.QtCore import QObject, Signal

from win_utils import log

IDLE_STATE = {
    "active": False,
    "title": "",
    "artist": "",
    "album": "",
    "app": "",
    "source": "",
    "status": "idle",
    "position": 0.0,
    "duration": 0.0,
    "can_seek": False,
    "can_next": False,
    "can_prev": False,
    "can_toggle": False,
    "key": "",
}

_APP_MAP = [
    ("spotify", "Spotify"),
    ("chrome", "Google Chrome"),
    ("msedge", "Microsoft Edge"),
    ("edge", "Microsoft Edge"),
    ("firefox", "Firefox"),
    ("brave", "Brave"),
    ("opera", "Opera"),
    ("vivaldi", "Vivaldi"),
    ("zune", "Media Player"),
    ("wmplayer", "Media Player"),
    ("microsoft.media.player", "Media Player"),
    ("mediaplayer", "Media Player"),
    ("music.ui", "YouTube Music"),
    ("youtubemusic", "YouTube Music"),
    ("youtube-music", "YouTube Music"),
    ("foobar", "foobar2000"),
    ("vlc", "VLC"),
    ("itunes", "iTunes"),
    ("applemusic", "Apple Music"),
    ("tidal", "TIDAL"),
    ("aimp", "AIMP"),
    ("musicbee", "MusicBee"),
    ("deezer", "Deezer"),
    ("soundcloud", "SoundCloud"),
    ("code", "VS Code"),
    ("discord", "Discord"),
    ("telegram", "Telegram"),
    ("zoom", "Zoom"),
    ("mpv", "mpv"),
    ("potplayer", "PotPlayer"),
]


def friendly_app(aumid: str) -> str:
    if not aumid:
        return ""
    s = aumid.lower()
    for needle, name in _APP_MAP:
        if needle in s:
            return name
    tail = s.replace("\\", "/").split("/")[-1]
    if tail.endswith(".exe"):
        tail = tail[:-4]
    return tail.replace("_", " ").replace("-", " ").title() if tail else ""


def _td_seconds(td) -> float:
    if td is None:
        return 0.0
    try:
        if hasattr(td, "total_seconds"):
            return float(td.total_seconds())
        return float(td) / 10_000_000.0
    except Exception:
        return 0.0


class MediaService(QObject):
    """Polls the Windows SMTC session on a background thread."""

    stateChanged = Signal(dict)
    thumbnailChanged = Signal(bytes)
    unavailable = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loop = None
        self._kick = None
        self._mgr = None
        self._thumb_key = ""
        self._thumb_data = b""
        self._last_emitted = None
        self._state = dict(IDLE_STATE)
        self._thread = threading.Thread(target=self._thread_main, name="WinNotchMedia", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------ thread side
    def _thread_main(self):
        try:
            from winrt.runtime import init_apartment
            try:
                init_apartment()
            except Exception:
                pass
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            loop.run_until_complete(self._main())
        except Exception as e:
            log(f"media thread crashed: {e!r}")
            try:
                self.unavailable.emit(str(e))
            except Exception:
                pass

    async def _main(self):
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
        self._kick = asyncio.Event()
        self._mgr = await Manager.request_async()
        while True:
            try:
                await self._poll()
            except Exception as e:
                log(f"media poll error: {e!r}")
            self._kick.clear()
            try:
                await asyncio.wait_for(self._kick.wait(), timeout=0.45)
            except asyncio.TimeoutError:
                pass

    async def _read_thumbnail(self, thumb) -> bytes:
        try:
            stream = await thumb.open_read_async()
            size = int(stream.size)
            if size <= 0 or size > 12_000_000:
                return b""
            from winrt.windows.storage.streams import DataReader
            reader = DataReader(stream)
            await reader.load_async(size)
            buf = bytearray(size)
            reader.read_bytes(buf)
            return bytes(buf)
        except Exception as e:
            log(f"thumbnail error: {e!r}")
            return b""

    async def _poll(self):
        mgr = self._mgr
        sess = mgr.get_current_session() if mgr is not None else None
        if sess is None:
            self._emit_idle()
            return
        try:
            props = await sess.try_get_media_properties_async()
        except Exception:
            self._emit_idle()
            return
        if props is None or not (props.title or "").strip():
            self._emit_idle()
            return

        info = sess.get_playback_info()
        tl = sess.get_timeline_properties()
        ctrl = info.controls

        raw_status = int(info.playback_status) if info is not None else 0
        if raw_status == 4:
            status = "playing"
        elif raw_status == 5:
            status = "paused"
        else:
            status = "stopped"

        title = (props.title or "").strip()
        artist = (props.artist or "").strip()
        album = (props.album_title or "").strip()
        aumid = sess.source_app_user_model_id or ""
        app = friendly_app(aumid)

        pos = max(0.0, _td_seconds(tl.position))
        dur = max(0.0, _td_seconds(tl.end_time))
        if dur > 0:
            pos = min(pos, dur)

        key = f"{aumid}|{title}|{artist}|{album}"
        if key != self._thumb_key:
            self._thumb_key = key
            thumb = props.thumbnail
            data = await self._read_thumbnail(thumb) if thumb is not None else b""
            self._thumb_data = data
            self.thumbnailChanged.emit(data)

        st = {
            "active": True,
            "title": title,
            "artist": artist,
            "album": album,
            "app": app or "Media",
            "source": aumid,
            "status": status,
            "position": pos,
            "duration": dur,
            "can_seek": bool(getattr(ctrl, "is_playback_position_enabled", False)) and dur > 0,
            "can_next": bool(getattr(ctrl, "is_next_enabled", False)),
            "can_prev": bool(getattr(ctrl, "is_previous_enabled", False)),
            "can_toggle": bool(getattr(ctrl, "is_play_pause_toggle_enabled", False)
                               or getattr(ctrl, "is_play_enabled", False)
                               or getattr(ctrl, "is_pause_enabled", False)),
            "key": key,
        }
        self._emit(st)

    def _emit_idle(self):
        if self._thumb_key:
            self._thumb_key = ""
            self._thumb_data = b""
            self.thumbnailChanged.emit(b"")
        self._emit(dict(IDLE_STATE))

    def _emit(self, st: dict):
        self._state = st
        # always emit when playing so the UI can interpolate position, but skip
        # redundant idle frames
        sig = (st["key"], st["status"], round(st["position"], 2), round(st["duration"], 2),
               st["can_seek"], st["can_next"], st["can_prev"], st["can_toggle"])
        if self._last_emitted == sig:
            return
        self._last_emitted = sig
        self.stateChanged.emit(dict(st))

    # ------------------------------------------------------------ UI side
    def state(self) -> dict:
        return dict(self._state)

    def thumbnail(self) -> bytes:
        """Last album-art bytes (PNG/JPG) delivered on thumbnailChanged, or b''."""
        return self._thumb_data

    def command(self, cmd: str, arg=None):
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(self._do_command(cmd, arg), loop)
        except Exception as e:
            log(f"media command failed: {e!r}")

    async def _do_command(self, cmd: str, arg=None):
        try:
            sess = self._mgr.get_current_session() if self._mgr is not None else None
            if sess is None:
                return
            if cmd == "toggle":
                await sess.try_toggle_play_pause_async()
            elif cmd == "play":
                await sess.try_play_async()
            elif cmd == "pause":
                await sess.try_pause_async()
            elif cmd == "next":
                await sess.try_skip_next_async()
            elif cmd == "prev":
                await sess.try_skip_previous_async()
            elif cmd == "seek":
                await sess.try_change_playback_position_async(
                    datetime.timedelta(seconds=max(0.0, float(arg or 0.0))))
            self._kick.set()
        except Exception as e:
            log(f"media command {cmd} failed: {e!r}")


# ====================================================================== demo service
class DemoMedia(QObject):
    """Offline demo / preview source (WINNOTCH_DEMO=1). Simulates a media session."""

    stateChanged = Signal(dict)
    thumbnailChanged = Signal(bytes)
    unavailable = Signal(str)

    TRACKS = [
        ("Sweater Weather", "The Neighbourhood", "I Love You.", "Spotify", (124, 92, 250), (244, 114, 182), 238.0),
        ("After Dark", "Mr.Kitty", "Time", "Spotify", (56, 189, 248), (139, 92, 246), 197.0),
        ("Midnight City", "M83", "Hurry Up, We're Dreaming", "YouTube Music", (244, 114, 182), (251, 146, 60), 243.0),
        ("The Night We Met", "Lord Huron", "Strange Trails", "Media Player", (52, 211, 153), (59, 130, 246), 208.0),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._idx = 0
        self._status = "playing"
        self._pos = 42.0
        self._last_time = time.monotonic()
        self._was_pos = self._pos
        self._key = ""
        self._timer = None
        self._thumbs = {}
        self._thumb_data = b""
        from PySide6.QtCore import QTimer
        self._timer = QTimer(self)
        self._timer.setInterval(450)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._send_track(initial=True)

    def _make_cover(self, i):
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
        from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QFont
        title, artist, album, app, c1, c2, dur = self.TRACKS[i]
        size = 320
        img = QImage(size, size, QImage.Format.Format_RGB32)
        img.fill(QColor(c1[0], c1[1], c1[2]))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        g = QLinearGradient(0, 0, size, size)
        g.setColorAt(0.0, QColor(*c1))
        g.setColorAt(1.0, QColor(*c2))
        p.fillRect(0, 0, size, size, g)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 26))
        p.drawEllipse(QRectF(-60, size - 170, 280, 280))
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QRectF(size - 150, -70, 260, 260))
        # vinyl disc
        p.setBrush(QColor(12, 12, 18, 218))
        p.drawEllipse(QRectF(70, 70, 180, 180))
        p.setBrush(QColor(c2[0], c2[1], c2[2], 255))
        p.drawEllipse(QRectF(140, 140, 40, 40))
        p.setBrush(QColor(10, 10, 14, 255))
        p.drawEllipse(QRectF(157, 157, 6, 6))
        p.setPen(QColor(255, 255, 255))
        f = QFont("Segoe UI", 15)
        f.setWeight(QFont.Weight.Bold)
        p.setFont(f)
        p.drawText(QRectF(14, size - 58, size - 28, 24), Qt.AlignmentFlag.AlignLeft, title[:22])
        f2 = QFont("Segoe UI", 10)
        p.setFont(f2)
        p.setPen(QColor(255, 255, 255, 200))
        p.drawText(QRectF(14, size - 34, size - 28, 20), Qt.AlignmentFlag.AlignLeft, artist)
        p.end()
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        buf.close()
        return bytes(ba)

    def _send_track(self, initial=False):
        title, artist, album, app, c1, c2, dur = self.TRACKS[self._idx]
        self._key = f"demo|{title}"
        data = self._thumbs.get(self._idx)
        if data is None:
            data = self._thumbs[self._idx] = self._make_cover(self._idx)
        self._thumb_data = data
        self.thumbnailChanged.emit(data)
        self._was_pos = self._pos
        self._last_time = time.monotonic()
        self._emit()

    def _current_pos(self):
        if self._status == "playing":
            return min(self.TRACKS[self._idx][6], self._was_pos + (time.monotonic() - self._last_time))
        return self._was_pos

    def _emit(self):
        title, artist, album, app, *_rest, dur = self.TRACKS[self._idx]
        pos = self._current_pos()
        st = {
            "active": True, "title": title, "artist": artist, "album": album, "app": app,
            "source": "demo", "status": self._status, "position": pos, "duration": dur,
            "can_seek": True, "can_next": True, "can_prev": True, "can_toggle": True,
            "key": self._key,
        }
        self.stateChanged.emit(st)

    def _tick(self):
        if self._status == "playing" and self._current_pos() >= self.TRACKS[self._idx][6] - 0.2:
            self._next()
            return
        self._emit()

    def _next(self):
        self._idx = (self._idx + 1) % len(self.TRACKS)
        self._pos = 0.0
        self._status = "playing"
        self._send_track()

    def _prev(self):
        self._idx = (self._idx - 1) % len(self.TRACKS)
        self._pos = 0.0
        self._status = "playing"
        self._send_track()

    def thumbnail(self) -> bytes:
        return self._thumb_data

    def state(self) -> dict:
        title, artist, album, app, *_rest, dur = self.TRACKS[self._idx]
        return {"active": True, "title": title, "artist": artist, "album": album, "app": app,
                "source": "demo", "status": self._status, "position": self._current_pos(),
                "duration": dur, "can_seek": True, "can_next": True, "can_prev": True,
                "can_toggle": True, "key": self._key}

    def command(self, cmd: str, arg=None):
        if cmd == "toggle":
            self._was_pos = self._current_pos()
            self._last_time = time.monotonic()
            self._status = "paused" if self._status == "playing" else "playing"
        elif cmd == "play":
            self._was_pos = self._current_pos()
            self._last_time = time.monotonic()
            self._status = "playing"
        elif cmd == "pause":
            self._was_pos = self._current_pos()
            self._last_time = time.monotonic()
            self._status = "paused"
        elif cmd == "next":
            self._next()
            return
        elif cmd == "prev":
            self._prev()
            return
        elif cmd == "seek":
            self._pos = float(arg or 0.0)
            self._was_pos = self._pos
            self._last_time = time.monotonic()
        self._emit()
