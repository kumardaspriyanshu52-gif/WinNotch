"""Heavier feature panes: Terminal, GitHub, AI Chat, AI Usage, Discord, Files, Wallpapers, Memory."""
from __future__ import annotations

import ctypes
import datetime as _dt
import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QImageReader, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPlainTextEdit,
    QScrollArea, QVBoxLayout, QWidget,
)

import services
import theme
import win_utils
from pane_kit import (
    BrandMark, FormDialog, HeatLegend, Heatmap, Pane, Ring, StatCard, clear_layout, draw_wrapped,
    fmt_cost, fmt_tokens, lbl, scroll_area, toast, tracked_lbl,
)
from theme import (
    AMBER, DIM, GREEN, INK, MUTED, RED, TEXT, glyph, icon_font, mono_font, ui_font,
)
from widgets import (
    AccentSlider, EmptyHint, GlassCard, IconButton, PillButton, ToggleSwitch, draw_brand_icon,
    draw_glyph, elide, paint_card, prep_painter,
)


# ====================================================================== Terminal
class _CmdLineEdit(QLineEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.history = []
        self._hidx = 0

    def event(self, e):
        if e.type() == e.Type.KeyPress:
            if e.key() == Qt.Key.Key_Up and self.history:
                self._hidx = max(0, self._hidx - 1)
                self.setText(self.history[self._hidx])
                return True
            if e.key() == Qt.Key.Key_Down and self.history:
                self._hidx = min(len(self.history), self._hidx + 1)
                self.setText(self.history[self._hidx] if self._hidx < len(self.history) else "")
                return True
        return super().event(e)


class _TermTabs(QWidget):
    tabChosen = Signal(int)
    tabClosed = Signal(int)
    addClicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tabs = []
        self.active = 0
        self._hover = None
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_tabs(self, tabs, active):
        self.tabs = tabs
        self.active = active
        self.update()

    def _metrics(self):
        n = max(1, len(self.tabs))
        tw = 66.0 if n > 1 else 52.0
        out = []
        x = 0.0
        for i in range(len(self.tabs)):
            out.append((i, QRectF(x, 1.0, tw, 22.0)))
            x += tw + 4.0
        plus = QRectF(x + 2.0, 2.0, 20.0, 20.0)
        return out, plus

    def _hit(self, pos):
        rects, plus = self._metrics()
        for i, r in rects:
            if r.contains(pos):
                if len(self.tabs) > 1:
                    cr = QRectF(r.right() - 16.0, r.top() + 2.0, 14.0, 18.0)
                    if cr.contains(pos):
                        return ("close", i)
                return ("tab", i)
        if plus.contains(pos):
            return ("add", -1)
        return (None, -1)

    def mouseMoveEvent(self, e):
        h = self._hit(e.position())
        if h != self._hover:
            self._hover = h
            self.setCursor(Qt.CursorShape.PointingHandCursor if h[0] else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self._hover = None
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        kind, idx = self._hit(e.position())
        if kind == "close":
            self.tabClosed.emit(idx)
        elif kind == "tab":
            self.tabChosen.emit(idx)
        elif kind == "add":
            self.addClicked.emit()
        e.accept()

    def paintEvent(self, e):
        p = prep_painter(self)
        rects, plus = self._metrics()
        for i, r in rects:
            tab = self.tabs[i] if i < len(self.tabs) else {}
            active = i == self.active
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 36 if active else 14))
            p.drawRoundedRect(r, 7, 7)
            if active:
                p.setPen(QPen(QColor(255, 255, 255, 64), 1.0))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 7, 7)
            label = ("PS " if tab.get("shell") == "ps" else "CMD ") + str(i + 1)
            p.setFont(ui_font(9.6, QFont.Weight.DemiBold if active else QFont.Weight.Medium))
            p.setPen(QColor(244, 242, 238, 245 if active else 160))
            cr_w = 18.0 if len(self.tabs) > 1 else 0.0
            p.drawText(QRectF(r.left() + 7, r.top(), r.width() - 10 - cr_w, r.height()),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), label)
            if len(self.tabs) > 1:
                p.setFont(ui_font(12))
                p.setPen(QColor(244, 242, 238, 150))
                p.drawText(QRectF(r.right() - 16, r.top(), 14, r.height()), int(Qt.AlignmentFlag.AlignCenter), "×")
        # plus
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 36 if self._hover == ("add", -1) else 16))
        p.drawRoundedRect(plus, 6, 6)
        draw_glyph(p, plus, "plus", 10.5, QColor(244, 242, 238, 210))
        p.end()


class TerminalPage(Pane):
    cmdDone = Signal(object, str, str, bool, str)

    def __init__(self, ctx, parent=None, W=604, H=358):
        super().__init__(ctx, parent, W, H)
        self._tabs = []
        self._active = 0
        home = str(Path.home())
        shell = str(ctx.settings.get("terminal_shell") or "ps")
        self._tabs.append(self._new_tab(shell, home))

        self.tabs_bar = _TermTabs(self)
        self.tabs_bar.tabChosen.connect(self._set_active)
        self.tabs_bar.tabClosed.connect(self._close_tab)
        self.tabs_bar.addClicked.connect(self._add_tab)

        self.btn_ps = PillButton("PS", "ghost", self, height=24, font_size=10, pad=16, min_width=38)
        self.btn_cmd = PillButton("CMD", "ghost", self, height=24, font_size=10, pad=16, min_width=44)
        self.btn_folder = PillButton("Folder", "ghost", self, height=24, font_size=10, pad=18)
        self.btn_clear = PillButton("Clear", "ghost", self, height=24, font_size=10, pad=18)
        self.btn_ps.clicked.connect(lambda: self._set_shell("ps"))
        self.btn_cmd.clicked.connect(lambda: self._set_shell("cmd"))
        self.btn_folder.clicked.connect(self._pick_folder)
        self.btn_clear.clicked.connect(self._clear)

        self.out = QPlainTextEdit(self)
        self.out.setReadOnly(True)
        self.out.setFont(mono_font(11))
        self.out.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.out.setStyleSheet(
            "QPlainTextEdit{background: rgba(255,255,255,0.055); color:#F4F2EE;"
            " border:1px solid rgba(255,255,255,0.10); border-radius:12px; padding:8px 10px;}"
        )
        self.out.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.out.document().setMaximumBlockCount(1200)
        self.out.setGeometry(0, 32, W, H - 32 - 42)

        self.input = _CmdLineEdit(self)
        self.input.setFont(mono_font(11))
        self.input.setPlaceholderText("Type a command and press Enter…")
        self.input.setStyleSheet(
            "QLineEdit{background: rgba(255,255,255,0.06); color:#F4F2EE;"
            " border:1px solid rgba(255,255,255,0.14); border-radius:12px; padding:5px 10px;}"
            "QLineEdit:focus{border:1px solid rgba(255,255,255,0.34); background:rgba(255,255,255,0.09);}"
        )
        self.input.returnPressed.connect(self._run)
        self.btn_run = PillButton("Run", "primary", self, height=32, font_size=11.5, pad=20)
        self.btn_run.clicked.connect(self._run)

        self._layout_header()
        ry = H - 32
        self.btn_run.move(W - self.btn_run.width(), ry)
        self.input.setGeometry(0, ry, W - self.btn_run.width() - 8, 32)
        self.cmdDone.connect(self._on_cmd_done, Qt.ConnectionType.QueuedConnection)
        self._set_active(0)

    # ---- tabs
    def _new_tab(self, shell: str, cwd: str) -> dict:
        name = "PowerShell" if shell == "ps" else "Command Prompt"
        d = {"shell": shell, "cwd": cwd, "history": [],
             "log": [f"WinNotch Terminal — {name} · {cwd}",
                     'Type a command and press Enter. Use "cd <folder>" to change folder.', ""]}
        return d

    def _layout_header(self):
        W = self.W
        clear_x = W - self.btn_clear.width()
        folder_x = clear_x - 6 - self.btn_folder.width()
        cmd_x = folder_x - 8 - self.btn_cmd.width()
        ps_x = cmd_x - 4 - self.btn_ps.width()
        self.btn_ps.move(ps_x, 1)
        self.btn_cmd.move(cmd_x, 1)
        self.btn_folder.move(folder_x, 1)
        self.btn_clear.move(clear_x, 1)
        self.tabs_bar.setGeometry(0, 0, max(40, ps_x - 8), 24)

    def _refresh_ui(self):
        tab = self._tabs[self._active]
        self.tabs_bar.set_tabs(self._tabs, self._active)
        self.tabs_bar.setGeometry(0, 0, max(40, self.btn_ps.x() - 8), 24)
        self.btn_ps.set_kind("primary" if tab["shell"] == "ps" else "ghost")
        self.btn_cmd.set_kind("primary" if tab["shell"] == "cmd" else "ghost")
        self.out.setPlainText("\n".join(tab["log"]))
        sb = self.out.verticalScrollBar()
        sb.setValue(sb.maximum())
        self.input.history = tab["history"]
        self.input._hidx = len(tab["history"])
        try:
            self.input.setFocus()
        except Exception:
            pass

    def _set_active(self, idx: int):
        if 0 <= idx < len(self._tabs):
            self._active = idx
            self._refresh_ui()

    def _add_tab(self):
        if len(self._tabs) >= 6:
            toast(self.ctx, "Up to 6 terminal tabs", "info")
            return
        cur = self._tabs[self._active]
        self._tabs.append(self._new_tab(cur["shell"], cur["cwd"]))
        self._active = len(self._tabs) - 1
        self._refresh_ui()

    def _close_tab(self, idx: int):
        if len(self._tabs) <= 1:
            return
        self._tabs.pop(idx)
        self._active = max(0, min(self._active, len(self._tabs) - 1))
        if idx < self._active:
            self._active -= 1
        self._refresh_ui()

    def _set_shell(self, shell: str):
        self._tabs[self._active]["shell"] = shell
        self.ctx.settings["terminal_shell"] = shell
        try:
            self.ctx.save_settings()
        except Exception:
            pass
        self._refresh_ui()

    def _pick_folder(self):
        tab = self._tabs[self._active]
        folder = QFileDialog.getExistingDirectory(self, "Choose terminal folder", tab["cwd"])
        if folder:
            tab["cwd"] = folder
            tab["log"].append(f"— folder: {folder}")
            self._refresh_ui()

    def _clear(self):
        tab = self._tabs[self._active]
        tab["log"] = []
        self._refresh_ui()

    def _run(self):
        cmd = self.input.text().strip()
        if not cmd:
            return
        tab = self._tabs[self._active]
        prompt = ("PS " if tab["shell"] == "ps" else "CMD ") + f"{tab['cwd']}> "
        tab["log"].append(prompt + cmd)
        tab["history"].append(cmd)
        self.input.clear()
        input_bar = self.input
        input_bar.history = tab["history"]
        input_bar._hidx = len(tab["history"])
        self.out.setPlainText("\n".join(tab["log"]))
        sb = self.out.verticalScrollBar()
        sb.setValue(sb.maximum())
        shell, cwd = tab["shell"], tab["cwd"]
        page = self

        def work():
            try:
                out, ncwd, ok = services.run_shell_command(cmd, cwd, shell)
            except Exception as ex:
                out, ncwd, ok = f"Error: {ex}\n", cwd, False
            try:
                page.cmdDone.emit(tab, cmd, out, ncwd, ok)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="WinNotchTerm").start()

    def _on_cmd_done(self, tab, cmd: str, out: str, ncwd: str, ok: bool):
        if tab not in self._tabs:
            return
        tab["cwd"] = ncwd
        if out:
            lines = out.rstrip("\n").splitlines()
            tab["log"].extend(lines)
        tab["log"].append("")
        if tab is self._tabs[self._active]:
            self.out.setPlainText("\n".join(tab["log"]))
            sb = self.out.verticalScrollBar()
            sb.setValue(sb.maximum())
        self.tabs_bar.update()

    def on_show(self):
        QTimer.singleShot(0, lambda: self.input.setFocus())


# ====================================================================== GitHub
class GitHubPage(Pane):
    def __init__(self, ctx, parent=None, W=644, H=264):
        super().__init__(ctx, parent, W, H)
        now = _dt.date.today()
        self._year = now.year
        self._data = None

        self.title_lbl = lbl(self, "GitHub", 15, QFont.Weight.DemiBold)
        self.title_lbl.setGeometry(0, 0, 90, 24)
        self.sub_lbl = lbl(self, "Your GitHub graph & repos", 9.6, color=MUTED)
        self.sub_lbl.setGeometry(0, 22, W - 300, 16)

        self.repos_btn = PillButton("Repos", "ghost", self, height=24, font_size=10, pad=18)
        self.prev_btn = IconButton("chevron_left", 24, 11, self, tooltip="Previous year")
        self.year_lbl = lbl(self, str(self._year), 10.5, QFont.Weight.DemiBold, align=Qt.AlignmentFlag.AlignCenter)
        self.year_lbl.setGeometry(0, 1, 44, 22)
        self.next_btn = IconButton("chevron_right", 24, 11, self, tooltip="Next year")
        self.user_btn = PillButton("User", "ghost", self, height=24, font_size=10, pad=16)
        self.sync_btn = PillButton("Sync", "soft", self, height=24, font_size=10, pad=16)

        self._place_header_buttons()
        self.repos_btn.clicked.connect(self._open_repos)
        self.prev_btn.clicked.connect(lambda: self._shift_year(-1))
        self.next_btn.clicked.connect(lambda: self._shift_year(1))
        self.user_btn.clicked.connect(self._prompt_user)
        self.sync_btn.clicked.connect(self._sync_force)

        self.cards = []
        for t in ("TOTAL", "TODAY", "DAY STREAK", "LONGEST"):
            c = StatCard(t, self)
            self.cards.append(c)
        cw = (W - 24) // 4
        for i, c in enumerate(self.cards):
            c.setGeometry(i * (cw + 8), 44, cw, 62)

        self.heat = Heatmap(self)
        self.heat.setGeometry(0, 114, W, 88)
        self.legend = HeatLegend(self)
        self.legend.move(W - 96, 210)
        self.status_lbl = lbl(self, "", 9.6, color=MUTED)
        self.status_lbl.setGeometry(0, 210, W - 106, 18)

        ctx.github.loaded.connect(self._on_loaded)
        ctx.github.failed.connect(self._on_failed)
        self._refresh_user_header()

    def _place_header_buttons(self):
        W = self.W
        sync_x = W - self.sync_btn.width()
        user_x = sync_x - 6 - self.user_btn.width()
        next_x = user_x - 8 - 24
        self.year_lbl.setGeometry(next_x - 44, 1, 44, 22)
        prev_x = next_x - 44 - 24
        repos_x = prev_x - 8 - self.repos_btn.width()
        self.sync_btn.move(sync_x, 1)
        self.user_btn.move(user_x, 1)
        self.next_btn.move(next_x, 1)
        self.prev_btn.move(prev_x, 1)
        self.repos_btn.move(repos_x, 1)
        self.sub_lbl.setGeometry(0, 22, max(80, repos_x - 12), 16)

    def _refresh_user_header(self):
        user = str(self.ctx.settings.get("github_user") or "").strip().lstrip("@")
        self.user_btn.set_text("User" if user else "Set")
        self._place_header_buttons()
        self.user_btn.move(self.user_btn.x() + (0 if user else 0), 1)
        if user:
            self.sub_lbl.setText(f"@{user} · {self._year}")
        else:
            self.sub_lbl.setText("Your GitHub graph & repos — set a username to begin")
        self.year_lbl.setText(str(self._year))

    def _fetch(self):
        user = str(self.ctx.settings.get("github_user") or "").strip().lstrip("@")
        if not user:
            self.status_lbl.setText("Set your GitHub username to load contributions")
            return
        self._refresh_user_header()
        self.status_lbl.setText(f"Loading @{user} contributions…")
        self.ctx.github.fetch(user, self._year)

    def _sync_force(self):
        user = str(self.ctx.settings.get("github_user") or "").strip().lstrip("@")
        if not user:
            self._prompt_user()
            return
        self.ctx.github.cache.pop(self.ctx.github.key(user, self._year), None)
        self.status_lbl.setText("Syncing…")
        self.ctx.github.fetch(user, self._year)

    def _shift_year(self, delta: int):
        y = max(2008, min(_dt.date.today().year, self._year + delta))
        if y == self._year:
            return
        self._year = y
        self._data = None
        self.heat.set_data([], y)
        self._reset_cards()
        self._fetch()

    def _reset_cards(self):
        for c in self.cards:
            c.set_stat("—", "")

    def _prompt_user(self):
        cur = str(self.ctx.settings.get("github_user") or "")
        dlg = FormDialog(self, "GitHub username", [("USERNAME", "octocat", cur, False)], ok_text="Save")
        if dlg.exec():
            val = dlg.values()[0].strip().lstrip("@")
            self.ctx.settings["github_user"] = val
            try:
                self.ctx.save_settings()
            except Exception:
                pass
            self._data = None
            self._fetch()

    def _open_repos(self):
        user = str(self.ctx.settings.get("github_user") or "").strip().lstrip("@")
        if not user:
            self._prompt_user()
            return
        self.ctx.web.open_url(f"https://github.com/{user}?tab=repositories", app_window=False)
        toast(self.ctx, f"Opening @{user}'s repositories", "info")

    def _on_loaded(self, user: str, year: int, data: dict):
        if int(year) != self._year:
            return
        self._data = data
        contribs = data.get("contributions") or []
        by_date = {}
        for c in contribs:
            try:
                by_date[str(c.get("date"))[:10]] = int(c.get("count") or 0)
            except Exception:
                continue
        jan1 = _dt.date(year, 1, 1)
        end = min(_dt.date(year, 12, 31), _dt.date.today()) if year == _dt.date.today().year else _dt.date(year, 12, 31)
        d = jan1
        longest = cur = 0
        while d <= end:
            c = by_date.get(d.isoformat(), 0)
            if c > 0:
                cur += 1
                longest = max(longest, cur)
            else:
                cur = 0
            d += _dt.timedelta(days=1)
        # current day streak (today, or yesterday if today has none yet)
        streak = 0
        d = _dt.date.today() if year == _dt.date.today().year else end
        if d.year == year and by_date.get(d.isoformat(), 0) <= 0:
            d -= _dt.timedelta(days=1)
        while d.year == year and by_date.get(d.isoformat(), 0) > 0:
            streak += 1
            d -= _dt.timedelta(days=1)
        total = int(data.get("total") or sum(by_date.values()))
        today_key = _dt.date.today().isoformat()
        today = by_date.get(today_key, 0) if year == _dt.date.today().year else 0
        self.cards[0].set_stat(f"{total:,}", "contributions")
        self.cards[1].set_stat(f"{today:,}", "today")
        self.cards[2].set_stat(f"{streak}", "day" if streak == 1 else "days")
        self.cards[3].set_stat(f"{longest}", "days")
        self.heat.set_data(contribs, year)
        self.status_lbl.setText(f"Updated just now · {len(by_date):,} active days")
        self._refresh_user_header()

    def _on_failed(self, msg: str):
        self.status_lbl.setText(msg[:80])
        toast(self.ctx, msg, "warn")

    def on_show(self):
        self._refresh_user_header()
        user = str(self.ctx.settings.get("github_user") or "").strip().lstrip("@")
        if user:
            key = self.ctx.github.key(user, self._year)
            if key not in self.ctx.github.cache:
                self._fetch()
            else:
                self._on_loaded(user, self._year, self.ctx.github.cache[key])
        else:
            self.status_lbl.setText("Set your GitHub username to load contributions")


# ====================================================================== AI Chat
class _AiEmpty(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.provider = "claude"
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_provider(self, key: str):
        self.provider = key
        self.update()

    def paintEvent(self, e):
        p = prep_painter(self)
        w, h = float(self.width()), float(self.height())
        cx, cy = w * 0.5, h * 0.5 - 26
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 22))
        p.drawEllipse(QPointF(cx, cy), 30, 30)
        draw_brand_icon(p, cx, cy, 28, self.provider)
        label = self.provider if self.provider != "chatgpt" else "chatgpt"
        names = {"claude": "Claude", "chatgpt": "ChatGPT", "gemini": "Gemini", "freebuff": "Freebuff"}
        p.setFont(ui_font(14.5, QFont.Weight.DemiBold))
        p.setPen(QColor(244, 242, 238))
        p.drawText(QRectF(0, cy + 40, w, 22), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                   f"Ask {names.get(label, 'AI')} anything")
        p.setFont(ui_font(11.5))
        p.setPen(QColor(206, 203, 196))
        p.drawText(QRectF(20, cy + 64, w - 40, 38),
                   int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                   "Connect an API key for cloud models, use a local CLI, or run Ollama for Freebuff.")
        p.end()


class AiChatPage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=312):
        super().__init__(ctx, parent, W, H)
        self._provider = "claude"
        self._history = []
        self._rows = []
        self._busy = False
        self._pending = None
        self._attached = False

        self.title_lbl = lbl(self, "AI Assistant", 14.5, QFont.Weight.DemiBold)
        self.title_lbl.setGeometry(0, 0, 160, 24)

        self.see_btn = PillButton("See Screen", "ghost", self, height=22, font_size=10, pad=18)
        self.connect_btn = PillButton("Connect", "ghost", self, height=22, font_size=10, pad=18)
        con_x = W - self.connect_btn.width()
        see_x = con_x - 6 - self.see_btn.width()
        self.connect_btn.move(con_x, 1)
        self.see_btn.move(see_x, 1)
        self.see_btn.clicked.connect(self._toggle_see_screen)
        self.connect_btn.clicked.connect(self._connect)

        self.provider_btns = {}
        x = 0
        for key, meta in ctx.ai_chat.PROVIDERS.items():
            b = PillButton(meta["label"], "ghost", self, height=22, font_size=10, pad=16, brand=key)
            b.move(x, 28)
            x += b.width() + 5
            b.clicked.connect(lambda checked=False, k=key: self._select_provider(k))
            self.provider_btns[key] = b
        self.clear_btn = PillButton("Clear", "ghost", self, height=22, font_size=10, pad=14)
        self.clear_btn.move(W - self.clear_btn.width(), 28)
        self.clear_btn.clicked.connect(self._clear)

        self.scroll, self.scroll_inner, self.msg_lay = scroll_area(self, 0, 56, W, H - 56 - 42, spacing=6)
        self.msg_lay.addStretch(0)
        self.empty = _AiEmpty(self)
        self.empty.setGeometry(0, 56, W, H - 56 - 42)
        self.empty.set_provider(self._provider)

        self.input = QLineEdit(self)
        self.input.setFont(ui_font(12))
        self.input.setPlaceholderText("Ask anything…")
        self.input.returnPressed.connect(self._send)
        self.input.setStyleSheet(
            "QLineEdit{background: rgba(255,255,255,0.07); color:#F4F2EE; border:1px solid rgba(255,255,255,0.14);"
            " border-radius:12px; padding:5px 10px;} QLineEdit:focus{border:1px solid rgba(255,255,255,0.34);}"
        )
        self.send_btn = PillButton("Send", "primary", self, height=32, font_size=11, pad=20)
        self.send_btn.clicked.connect(self._send)
        ry = H - 36
        self.send_btn.move(W - self.send_btn.width(), ry)
        self.input.setGeometry(0, ry, W - self.send_btn.width() - 8, 32)

        ctx.ai_chat.reply.connect(self._on_reply)
        ctx.ai_chat.failed.connect(self._on_failed)
        self._select_provider(self._provider)

    def _select_provider(self, key: str):
        if key not in self.ctx.ai_chat.PROVIDERS:
            return
        self._provider = key
        for k, b in self.provider_btns.items():
            b.set_kind("primary" if k == key else "ghost")
        self.empty.set_provider(key)

    def _set_empty_visible(self, vis: bool):
        self.empty.setVisible(vis and not self._rows)

    def _add_bubble(self, role: str, text: str) -> QLabel:
        row = QWidget(self.scroll_inner)
        row.setStyleSheet("background: transparent;")
        hl = QHBoxLayout(row)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(0)
        b = QLabel(str(text), row)
        b.setFont(ui_font(12))
        b.setWordWrap(True)
        b.setMaximumWidth(int(self.W * 0.76))
        b.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if role == "user":
            b.setStyleSheet("background: rgba(244,242,238,0.94); color:#0C0C0E; border-radius:12px; padding:7px 10px;")
            hl.addStretch(1)
            hl.addWidget(b)
        else:
            b.setStyleSheet("background: rgba(255,255,255,0.09); color:#F4F2EE; border:1px solid rgba(255,255,255,0.12);"
                            " border-radius:12px; padding:7px 10px;")
            hl.addWidget(b)
            hl.addStretch(1)
        # keep trailing stretch at the end of the vertical layout
        count = self.msg_lay.count()
        if count and self.msg_lay.itemAt(count - 1).spacerItem() is not None:
            self.msg_lay.insertWidget(count - 1, row)
        else:
            self.msg_lay.addWidget(row)
        self._rows.append(row)
        self._set_empty_visible(False)
        QTimer.singleShot(0, self._scroll_bottom)
        return b

    def _scroll_bottom(self):
        sb = self.scroll.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _send(self):
        text = self.input.text().strip()
        if not text:
            return
        if self._busy:
            toast(self.ctx, "Still waiting for the last reply…", "info")
            return
        self.input.clear()
        self._set_empty_visible(False)
        self._add_bubble("user", text)
        self._history.append(("user", text))
        self._pending = self._add_bubble("assistant", "…")
        self._busy = True
        img = ""
        if self._attached:
            img = services.ai_screenshot_path()
            if not os.path.isfile(img):
                img = ""
                services.cleanup_ai_screenshot()
        hist = list(self._history[:-1])
        provider = self._provider
        if self._attached:
            self._attached = False
            self.see_btn.set_text("See Screen")
            self.see_btn.set_kind("ghost")
        self.ctx.ai_chat.send(provider, text, hist, img)

    def _on_reply(self, provider: str, text: str):
        if not self._busy or self._pending is None:
            return
        try:
            self._pending.setText(text.strip() or "(empty reply)")
        except RuntimeError:
            pass
        self._history.append(("assistant", text.strip()))
        self._busy = False
        self._pending = None
        QTimer.singleShot(0, self._scroll_bottom)

    def _on_failed(self, provider: str, msg: str):
        if not self._busy or self._pending is None:
            return
        try:
            self._pending.setText(f"Could not reach {self.ctx.ai_chat.PROVIDERS.get(provider, {}).get('label', provider)}: {msg}")
        except RuntimeError:
            pass
        self._busy = False
        self._pending = None
        QTimer.singleShot(0, self._scroll_bottom)

    def _clear(self):
        was_busy = self._busy
        clear_layout(self.msg_lay)
        self.msg_lay.addStretch(0)
        self._rows = []
        self._history = []
        self._attached = False
        self.see_btn.set_text("See Screen")
        self.see_btn.set_kind("ghost")
        self._pending = None
        self._busy = False
        self._set_empty_visible(True)
        if not was_busy:
            services.cleanup_ai_screenshot()

    def _toggle_see_screen(self):
        if self._attached:
            self._attached = False
            self.see_btn.set_text("See Screen")
            self.see_btn.set_kind("ghost")
            services.cleanup_ai_screenshot()
            return
        path = services.ai_screenshot_path()
        ok = False
        try:
            ok = bool(self.ctx.ai_chat.capture_screen(path))
        except Exception:
            ok = False
        if ok and os.path.isfile(path):
            self._attached = True
            self.see_btn.set_text("Screen On")
            self.see_btn.set_kind("primary")
            toast(self.ctx, "Screen will be attached to your next message", "success")
        else:
            services.cleanup_ai_screenshot(path)
            toast(self.ctx, "Could not capture the screen", "warn")

    def _connect(self):
        provider = self._provider
        meta = self.ctx.ai_chat.PROVIDERS[provider]
        label = meta["label"]
        if provider == "freebuff":
            cur = str(self.ctx.settings.get("ollama_model") or "llama3.2")
            text, ok = QInputDialog.getText(self, "Freebuff", "Local Ollama model (leave empty for default):", text=cur)
            if ok:
                self.ctx.settings["ollama_model"] = text.strip()
                try:
                    self.ctx.save_settings()
                except Exception:
                    pass
                toast(self.ctx, f"Freebuff will use local Ollama ({text.strip() or 'default'})", "success")
            return
        cur = self.ctx.ai_chat.key_for(provider)
        text, ok = QInputDialog.getText(self, f"Connect {label}",
                                        f"{label} API key (encrypted locally with Windows DPAPI):",
                                        QLineEdit.EchoMode.Password, cur)
        if ok:
            saved = self.ctx.ai_chat.set_key(provider, text)
            if saved:
                toast(self.ctx, f"{label} key {'saved' if text.strip() else 'removed'}",
                      "success" if text.strip() else "info")
            elif text.strip():
                toast(self.ctx, f"Could not encrypt {label} key on disk — kept for this session only", "error")
            else:
                toast(self.ctx, f"Could not save settings — {label} key may return on restart", "warn")

    def on_show(self):
        QTimer.singleShot(0, lambda: self.input.setFocus())


# ====================================================================== AI Usage
class _UsageRow(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._model = ""
        self._tokens = 0
        self._cost = 0.0
        self.setFixedHeight(34)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_data(self, model: str, tokens, cost):
        self._model = str(model)
        self._tokens = tokens
        self._cost = cost
        self.update()

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        paint_card(p, r, 12, QColor(255, 255, 255, 16))
        p.setFont(ui_font(11.5, QFont.Weight.DemiBold))
        p.setPen(QColor(244, 242, 238))
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(12, 0, r.width() - 190, r.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   fm.elidedText(self._model, Qt.TextElideMode.ElideRight, int(r.width() - 190)))
        p.setFont(mono_font(10.5))
        p.setPen(QColor(206, 203, 196))
        p.drawText(QRectF(r.width() - 186, 0, 96, r.height()),
                   int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), f"{fmt_tokens(self._tokens)} tok")
        p.drawText(QRectF(r.width() - 84, 0, 72, r.height()),
                   int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), fmt_cost(self._cost))
        p.end()


class AiUsagePage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=276):
        super().__init__(ctx, parent, W, H)
        self._data = None
        self.title_lbl = lbl(self, "AI usage", 15, QFont.Weight.DemiBold)
        self.title_lbl.setGeometry(0, 0, 120, 24)
        self.sub_lbl = lbl(self, "Scanning installed AI tools…", 9.6, color=MUTED)
        self.sub_lbl.setGeometry(0, 21, W - 96, 16)
        self.refresh_btn = PillButton("Refresh", "ghost", self, height=24, font_size=10, pad=16)
        self.refresh_btn.move(W - self.refresh_btn.width(), 1)
        self.refresh_btn.clicked.connect(lambda: self._scan(force=True))

        w = (W - 16) // 3
        self.cards = []
        for i, title in enumerate(("TODAY", "7 DAYS", "ALL-TIME")):
            c = StatCard(title, self)
            c.setGeometry(i * (w + 8), 42, w if i < 2 else W - 2 * (w + 8), 64)
            self.cards.append(c)

        self.scroll, self.inner, self.lay = scroll_area(self, 0, 114, W, H - 114 - 26, spacing=5)
        self.empty_lbl = lbl(self, "No usage found yet — run Claude Code, Codex or Gemini CLI and refresh.",
                             10.5, color=MUTED, align=Qt.AlignmentFlag.AlignCenter, wrap=True)
        self.empty_lbl.setGeometry(12, 120, 100, 40)

        self.footer_lbl = lbl(self, "Local CLI logs only · not scanned yet", 9.2, color=DIM)
        self.footer_lbl.setGeometry(0, H - 22, W, 18)

        ctx.ai_usage.scanned.connect(self._on_scanned)
        self._refresh_installed()

    def _refresh_installed(self):
        tools = list(self.ctx.ai_usage.installed_tools())
        if tools:
            self.sub_lbl.setText("Installed: " + " · ".join(tools))
        else:
            self.sub_lbl.setText("No local AI CLIs detected · connect a model in AI Chat")

    def _scan(self, force: bool = False):
        if self.ctx.ai_usage.scanning:
            return
        if not force and self._data and time.time() - float(self.ctx.ai_usage.last_scan or 0) < 30:
            return
        self.sub_lbl.setText("Scanning local AI logs…")
        self.refresh_btn.set_active(False)
        self.ctx.ai_usage.scan()

    def _on_scanned(self, data: dict):
        self._data = data or {}
        self.refresh_btn.set_active(True)
        self._refresh_installed()
        today = self._data.get("today") or [0, 0.0]
        week = self._data.get("week") or [0, 0.0]
        allt = self._data.get("all") or [0, 0.0]
        self.cards[0].set_stat(fmt_tokens(today[0]), fmt_cost(today[1]))
        self.cards[1].set_stat(fmt_tokens(week[0]), fmt_cost(week[1]))
        self.cards[2].set_stat(fmt_tokens(allt[0]), fmt_cost(allt[1]))
        clear_layout(self.lay)
        self.empty_lbl.setParent(None)
        models = self._data.get("models") or []
        if not models:
            self.lay.addWidget(self.empty_lbl)
            self.lay.addStretch(1)
        else:
            self.empty_lbl.setParent(None)
            for m in models[:20]:
                row = _UsageRow(self.inner)
                row.set_data(str(m.get("model") or "unknown"), m.get("tokens"), m.get("cost"))
                self.lay.addWidget(row)
            self.lay.addStretch(1)
        n = self._data.get("records", 0)
        self.footer_lbl.setText(f"Scanned just now · {n:,} records found")

    def on_show(self):
        self._refresh_installed()
        self._scan(force=False)


# ====================================================================== Discord
class DiscordPage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=236):
        super().__init__(ctx, parent, W, H)
        self._chan_widgets = []

        # ---------------- setup view
        self.setup_view = QWidget(self)
        self.setup_view.setGeometry(0, 0, W, H)
        self.setup_view.setStyleSheet("background: transparent;")
        BrandMark("discord", 42, self.setup_view).move(0, 2)
        self.setup_title = lbl(self.setup_view, "Connect Discord", 15, QFont.Weight.DemiBold)
        self.setup_title.setGeometry(54, 4, W - 54, 24)
        self.setup_sub = lbl(self.setup_view,
                             "Add your Discord application's Client ID to control voice from the notch.",
                             10.5, color=MUTED, wrap=True)
        self.setup_sub.setGeometry(54, 26, W - 60, 34)
        tracked_lbl(self.setup_view, "CLIENT ID").setGeometry(0, 66, 200, 14)
        self.client_edit = QLineEdit(self.setup_view)
        self.client_edit.setFont(ui_font(12))
        self.client_edit.setPlaceholderText("Application Client ID")
        self.client_edit.setText(ctx.discord.client_id())
        self.client_edit.setGeometry(0, 82, W, 32)
        tracked_lbl(self.setup_view, "ACCESS TOKEN (OPTIONAL)").setGeometry(0, 120, 240, 14)
        self.token_edit = QLineEdit(self.setup_view)
        self.token_edit.setFont(ui_font(12))
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("Required for full voice control")
        self.token_edit.setText(ctx.discord.token())
        self.token_edit.setGeometry(0, 136, W, 32)
        self.setup_hint = lbl(self.setup_view, "Stored locally · talks to Discord desktop over its local IPC pipe.", 9.5, color=DIM)
        self.setup_hint.setGeometry(0, 174, W, 16)
        self.setup_btn = PillButton("Save & Connect", "primary", self.setup_view, height=30, font_size=11.5, pad=26)
        self.setup_btn.move(0, 198)
        self.setup_btn.clicked.connect(self._save_setup)

        # ---------------- main view
        self.main_view = QWidget(self)
        self.main_view.setGeometry(0, 0, W, H)
        self.main_view.setStyleSheet("background: transparent;")
        BrandMark("discord", 22, self.main_view).move(0, 2)
        self.title_lbl = lbl(self.main_view, "Discord", 14, QFont.Weight.DemiBold)
        self.title_lbl.setGeometry(28, 0, 68, 24)
        self.status_lbl = lbl(self.main_view, "", 10, color=MUTED)
        self.status_lbl.setGeometry(102, 0, 160, 24)
        self.disconnect_btn = PillButton("Connect", "primary", self.main_view, height=24, font_size=10, pad=16)
        self.open_btn = PillButton("Open Discord", "ghost", self.main_view, height=24, font_size=10, pad=16)
        self.disconnect_btn.clicked.connect(self._toggle_connect)
        self.open_btn.clicked.connect(lambda: self.ctx.discord.open_discord())
        self.error_lbl = lbl(self.main_view, "", 9.6, color="#FF9188")
        self.error_lbl.setGeometry(0, 28, W, 18)

        self.quick_lbl = tracked_lbl(self.main_view, "QUICK JOIN")
        self.quick_lbl.setGeometry(0, 52, 120, 14)
        self.add_chan_btn = PillButton("+ Add", "ghost", self.main_view, height=22, font_size=9.6, pad=12)
        self.add_chan_btn.move(W - self.add_chan_btn.width(), 47)
        self.add_chan_btn.clicked.connect(self._add_channel)

        self.mute_btn = PillButton("Mute", "ghost", self.main_view, height=24, font_size=10, pad=16)
        self.deafen_btn = PillButton("Deafen", "ghost", self.main_view, height=24, font_size=10, pad=16)
        self.ptt_btn = PillButton("VAD", "ghost", self.main_view, height=24, font_size=10, pad=16)
        self.krisp_btn = PillButton("Krisp", "ghost", self.main_view, height=24, font_size=10, pad=16)
        self.leave_btn = PillButton("Leave", "danger", self.main_view, height=24, font_size=10, pad=16)
        x = 0
        for b in (self.mute_btn, self.deafen_btn, self.ptt_btn, self.krisp_btn):
            b.move(x, 132)
            x += b.width() + 5
        self.leave_btn.move(W - self.leave_btn.width(), 132)
        self.mute_btn.clicked.connect(self._toggle_mute)
        self.deafen_btn.clicked.connect(self._toggle_deafen)
        self.ptt_btn.clicked.connect(self._toggle_ptt)
        self.krisp_btn.clicked.connect(self._toggle_krisp)
        self.leave_btn.clicked.connect(self._leave_voice)

        self.out_lbl = tracked_lbl(self.main_view, "OUTPUT")
        self.out_lbl.setGeometry(0, 168, 60, 20)
        self.vol_minus = PillButton("−", "ghost", self.main_view, height=24, font_size=12, pad=10, min_width=28)
        self.vol_minus.move(62, 166)
        self.vol_lbl = lbl(self.main_view, "100%", 11, QFont.Weight.DemiBold, align=Qt.AlignmentFlag.AlignCenter, mono=True)
        self.vol_lbl.setGeometry(92, 166, 46, 24)
        self.vol_plus = PillButton("+", "ghost", self.main_view, height=24, font_size=12, pad=10, min_width=28)
        self.vol_plus.move(140, 166)
        self.vol_minus.clicked.connect(lambda: self.ctx.discord.adjust_volume(-5))
        self.vol_plus.clicked.connect(lambda: self.ctx.discord.adjust_volume(5))

        self.footer_lbl = lbl(self.main_view, "Token unlocks full voice control · without it, channels open in Discord.",
                              9.4, color=DIM)
        self.footer_lbl.setGeometry(0, 204, W - 66, 18)
        self.setup_btn2 = PillButton("Setup", "ghost", self.main_view, height=22, font_size=9.4, pad=12)
        self.setup_btn2.move(W - self.setup_btn2.width(), 200)
        self.setup_btn2.clicked.connect(self._edit_setup)

        ctx.discord.changed.connect(self.refresh)
        ctx.discord.load_channels()
        self.refresh()

    # ---------------- setup actions
    def _save_setup(self):
        cid = self.client_edit.text().strip()
        tok = self.token_edit.text().strip()
        if not cid:
            toast(self.ctx, "Enter your Discord application Client ID", "warn")
            return
        self.ctx.discord.configure(cid, tok)
        ok = self.ctx.discord.connect()
        d = self.ctx.discord
        if ok:
            toast(self.ctx, "Discord connected" if d.authed else "Connected — add a token for voice control", "success")
        else:
            toast(self.ctx, d.error or "Could not reach Discord desktop", "warn")
        self.refresh()

    def _edit_setup(self):
        self.client_edit.setText(self.ctx.discord.client_id())
        self.token_edit.setText(self.ctx.discord.token())
        self.setup_view.setVisible(True)
        self.main_view.setVisible(False)
        self._editing = True

    def _toggle_connect(self):
        d = self.ctx.discord
        if d.connected:
            d.disconnect()
        else:
            d.connect()
            if d.connected:
                toast(self.ctx, "Discord connected", "success")
            elif d.error:
                toast(self.ctx, d.error, "warn")
        self.refresh()

    def _toggle_mute(self):
        v = self.ctx.discord.toggle_mute()
        toast(self.ctx, "Muted" if v else "Unmuted", "info")

    def _toggle_deafen(self):
        v = self.ctx.discord.toggle_deafen()
        toast(self.ctx, "Deafened" if v else "Undeafened", "info")

    def _toggle_ptt(self):
        self.ctx.discord.toggle_ptt()

    def _toggle_krisp(self):
        v = self.ctx.discord.toggle_krisp()
        toast(self.ctx, f"Krisp noise suppression {'on' if v else 'off'}", "info")

    def _leave_voice(self):
        self.ctx.discord.leave_voice()
        toast(self.ctx, "Left voice channel", "info")

    def _add_channel(self):
        dlg = FormDialog(self, "Add voice channel", [
            ("NAME", "General", "", False),
            ("CHANNEL ID", "123456789012345678", "", False),
            ("SERVER ID (OPTIONAL)", "", "", False),
        ], ok_text="Add")
        if not dlg.exec():
            return
        name, cid, guild = [v.strip() for v in dlg.values()]
        if not cid:
            toast(self.ctx, "Channel ID is required", "warn")
            return
        d = self.ctx.discord
        chans = list(d.channels) + [{"id": cid, "name": name or "Voice", "guild": guild}]
        d.save_channels(chans)
        toast(self.ctx, f"Added {name or 'Voice'}", "success")
        self.refresh()

    def _join(self, cid: str, name: str):
        d = self.ctx.discord
        if d.connected and d.authed:
            ok = d.join_voice(cid)
            toast(self.ctx, f"Joined {name}" if ok else (d.error or "Opening Discord…"),
                  "success" if ok else "info")
        else:
            d.open_discord(cid, "")
            toast(self.ctx, f"Opening {name} in Discord", "info")
        self.refresh()

    # ---------------- refresh
    def _clear_chan_widgets(self):
        for w in self._chan_widgets:
            try:
                w.setParent(None)
                w.deleteLater()
            except Exception:
                pass
        self._chan_widgets = []

    def _layout_channels(self):
        x, y = 0, 70
        max_y = 124
        for w in self._chan_widgets:
            if x + w.width() > self.W:
                x = 0
                y += 28
            if y > max_y:
                w.hide()
                continue
            w.move(x, y)
            w.show()
            x += w.width() + 5

    def refresh(self):
        d = self.ctx.discord
        configured = bool(d.client_id())
        if configured and getattr(self, "_editing", False):
            # stay in setup while editing until reconnected or setup saved
            pass
        if not configured:
            self.setup_view.setVisible(True)
            self.main_view.setVisible(False)
            return
        self._editing = False
        self.setup_view.setVisible(False)
        self.main_view.setVisible(True)

        # header buttons (right aligned; widths may change with text)
        self.disconnect_btn.set_text("Disconnect" if d.connected else "Connect")
        self.disconnect_btn.set_kind("ghost" if d.connected else "primary")
        disc_x = self.W - self.disconnect_btn.width()
        open_x = disc_x - 6 - self.open_btn.width()
        self.disconnect_btn.move(disc_x, 1)
        self.open_btn.move(open_x, 1)
        self.status_lbl.setGeometry(102, 0, max(40, open_x - 6 - 102), 24)

        status = f"In voice · {d.channel_name}" if (d.in_voice and d.channel_name) else d.status
        fm = QFontMetrics(self.status_lbl.font())
        self.status_lbl.setText(fm.elidedText(status, Qt.TextElideMode.ElideRight, self.status_lbl.width() - 2))

        err = d.error or ""
        if not err and not d.connected:
            err = "Connect with the Discord desktop app running to use voice controls."
        fm_e = QFontMetrics(self.error_lbl.font())
        self.error_lbl.setText(fm_e.elidedText(err, Qt.TextElideMode.ElideRight, self.W - 2) if err else "")

        # quick join channels
        self._clear_chan_widgets()
        for ch in d.channels[:8]:
            nm = str(ch.get("name") or "Voice")
            label = nm if len(nm) <= 16 else nm[:15] + "…"
            b = PillButton(label, "soft", self.main_view, height=24, font_size=9.8, pad=16, tooltip=f"Join {nm}")
            b.clicked.connect(lambda checked=False, cid=str(ch.get("id") or ""), name=nm: self._join(cid, name))
            self._chan_widgets.append(b)
        if not d.channels:
            hint = lbl(self.main_view, "Add a voice channel ID for one-tap joins", 10, color=DIM)
            hint.move(0, 74)
            self._chan_widgets.append(hint)
        self._layout_channels()

        # voice chips
        self.mute_btn.set_kind("primary" if d.self_mute else "ghost")
        self.deafen_btn.set_kind("primary" if d.self_deaf else "ghost")
        self.ptt_btn.set_text("PTT" if d.ptt else "VAD")
        self.ptt_btn.set_kind("primary" if d.ptt else "ghost")
        self.krisp_btn.set_kind("primary" if d.krisp else "ghost")
        self.leave_btn.setVisible(bool(d.in_voice))

        self.vol_lbl.setText(f"{int(d.output_volume)}%")
        self.footer_lbl.setText("Token unlocks full voice control · without it, channels open in Discord."
                                if not (d.connected and not d.authed)
                                else "Connected — add an access token in Setup to enable voice control.")

    def on_show(self):
        self.refresh()


# ====================================================================== Files
class _FileRow(QWidget):
    clicked = Signal(object)
    activated = Signal(object)

    def __init__(self, path: str, name: str, is_dir: bool, size: int, mtime: float, parent=None):
        super().__init__(parent)
        self.path = path
        self.name = name
        self.is_dir = is_dir
        self.size = size
        self.mtime = mtime
        self._hover = False
        self.setFixedHeight(28)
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
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self)

    def _icon(self):
        if self.is_dir:
            return "folder"
        ext = os.path.splitext(self.name)[1].lower()
        if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico"):
            return "image"
        if ext in (".mp3", ".wav", ".flac", ".m4a", ".ogg"):
            return "music"
        if ext in (".mp4", ".mkv", ".mov", ".avi", ".webm"):
            return "video"
        if ext in (".zip", ".7z", ".rar", ".tar", ".gz"):
            return "archive"
        if ext in (".exe", ".lnk", ".msi", ".bat", ".cmd", ".ps1"):
            return "apps"
        return "file"

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self._hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 28))
            p.drawRoundedRect(r, 8, 8)
        draw_glyph(p, QRectF(7, 2, 22, 24), self._icon(), 13.5,
                   QColor(244, 242, 238, 225 if self.is_dir else 175))
        p.setFont(ui_font(11.5, QFont.Weight.Medium if self.is_dir else QFont.Weight.Normal))
        p.setPen(QColor(244, 242, 238, 245 if self.is_dir else 220))
        fm = QFontMetrics(p.font())
        meta_w = 150
        p.drawText(QRectF(32, 0, r.width() - 38 - meta_w, r.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   fm.elidedText(self.name, Qt.TextElideMode.ElideMiddle, int(max(40, r.width() - 38 - meta_w))))
        p.setFont(mono_font(9.2))
        p.setPen(QColor(162, 160, 154))
        p.drawText(QRectF(r.width() - meta_w - 6, 0, 68, r.height()),
                   int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                   "" if self.is_dir else win_utils.human_size(self.size))
        try:
            mt = _dt.datetime.fromtimestamp(self.mtime).strftime("%Y-%m-%d %H:%M")
        except Exception:
            mt = ""
        p.drawText(QRectF(r.width() - 78, 0, 72, r.height()),
                   int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), mt)
        p.end()


class FilesPage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=268):
        super().__init__(ctx, parent, W, H)
        self._hist = []
        self._idx = -1
        self._cwd = ""

        self.back_btn = IconButton("chevron_left", 26, 12, self, tooltip="Back")
        self.up_btn = IconButton("up", 26, 12, self, tooltip="Up one folder")
        self.home_btn = IconButton("home", 26, 12, self, tooltip="Home")
        self.refresh_btn = IconButton("refresh", 26, 12, self, tooltip="Refresh")
        self.reveal_btn = IconButton("open", 26, 12, self, tooltip="Open folder in Explorer")
        for i, b in enumerate((self.back_btn, self.up_btn, self.home_btn, self.refresh_btn, self.reveal_btn)):
            b.move(i * 28, 0)
        self.back_btn.clicked.connect(self._go_back)
        self.up_btn.clicked.connect(self._go_up)
        self.home_btn.clicked.connect(lambda: self.navigate(str(Path.home())))
        self.refresh_btn.clicked.connect(self._refresh)
        self.reveal_btn.clicked.connect(self._reveal)

        self.path_edit = QLineEdit(self)
        self.path_edit.setFont(mono_font(10))
        self.path_edit.setGeometry(0, 32, W, 28)
        self.path_edit.setStyleSheet(
            "QLineEdit{background: rgba(255,255,255,0.06); color:#F4F2EE; border:1px solid rgba(255,255,255,0.12);"
            " border-radius:10px; padding:3px 10px;} QLineEdit:focus{border:1px solid rgba(255,255,255,0.32);}"
        )
        self.path_edit.returnPressed.connect(self._on_path_entered)

        self.scroll, self.inner, self.lay = scroll_area(self, 0, 64, W, H - 64 - 22, spacing=1)
        self.hint_lbl = lbl(self, "Double-click folders to open · click a file to reveal it in Explorer", 9.4, color=DIM)
        self.hint_lbl.setGeometry(0, H - 20, W, 16)

        start = Path.home() / "Pictures"
        self.navigate(str(start) if start.is_dir() else str(Path.home()))

    def _update_nav(self):
        self.back_btn.set_active(self._idx > 0)
        self.up_btn.set_active(bool(self._cwd) and os.path.dirname(self._cwd) != self._cwd)

    def _populate(self, path: str) -> bool:
        try:
            entries = list(os.scandir(path))
        except Exception as e:
            self.toast(f"Cannot open folder: {e}", "warn")
            return False
        dirs, files = [], []
        for ent in entries:
            try:
                is_dir = ent.is_dir()
                st = ent.stat()
                item = (ent.path, ent.name, is_dir, 0 if is_dir else int(st.st_size), float(st.st_mtime))
                (dirs if is_dir else files).append(item)
            except Exception:
                continue
        dirs.sort(key=lambda x: x[1].lower())
        files.sort(key=lambda x: x[1].lower())
        combined = (dirs + files)[:260]
        clear_layout(self.lay)
        if not combined:
            empty = lbl(self.inner, "This folder is empty", 11, color=MUTED, align=Qt.AlignmentFlag.AlignCenter)
            self.lay.addWidget(empty)
        else:
            for item in combined:
                row = _FileRow(*item, parent=self.inner)
                row.clicked.connect(self._row_clicked)
                row.activated.connect(self._row_activated)
                self.lay.addWidget(row)
        self.lay.addStretch(1)
        self._cwd = path
        self.path_edit.setText(path)
        self.path_edit.setCursorPosition(0)
        self._update_nav()
        return True

    def navigate(self, path: str, push: bool = True) -> bool:
        path = os.path.abspath(os.path.expandvars(os.path.expanduser(path.strip().strip('"'))))
        if not os.path.isdir(path):
            self.toast(f"Folder not found: {path}", "warn")
            return False
        if push and not self._populate(path):
            return False
        if push:
            self._hist = self._hist[: self._idx + 1]
            self._hist.append(path)
            self._idx = len(self._hist) - 1
            self._populate(path)
        return True

    def _go_back(self):
        if self._idx > 0:
            self._idx -= 1
            self._populate(self._hist[self._idx])

    def _go_up(self):
        parent = os.path.dirname(self._cwd.rstrip("\\/"))
        if parent and parent != self._cwd:
            self.navigate(parent)

    def _refresh(self):
        self._populate(self._cwd)

    def _on_path_entered(self):
        self.navigate(self.path_edit.text())

    def _reveal(self):
        services.open_path(self._cwd)

    def _row_clicked(self, row: _FileRow):
        if not row.is_dir:
            services.reveal_path(row.path)

    def _row_activated(self, row: _FileRow):
        if row.is_dir:
            self.navigate(row.path)
        else:
            services.open_path(row.path)

    def on_show(self):
        if self._cwd:
            self._refresh()


# ====================================================================== Wallpapers
class _WallpaperThumb(QWidget):
    clicked = Signal(str)

    def __init__(self, path: str, current: bool, parent=None):
        super().__init__(parent)
        self.path = path
        self._current = current
        self._hover = False
        self._pm = QPixmap()
        try:
            r = QImageReader(path)
            r.setAutoTransform(True)
            sz = r.size()
            if sz.isValid():
                w = 300
                h = int(max(1, sz.height() * w / max(1, sz.width())))
                r.setScaledSize(QSize(w, max(1, min(h, 420))))
            img = r.read()
            if not img.isNull():
                self._pm = QPixmap.fromImage(img)
        except Exception:
            pass
        self.setFixedSize(140, 80)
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
            self.clicked.emit(self.path)

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, 13, 13)
        p.save()
        p.setClipPath(path)
        if not self._pm.isNull():
            scaled = self._pm.scaled(int(r.width() * 1.0), int(r.height() * 1.0),
                                     Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                     Qt.TransformationMode.SmoothTransformation)
            x = max(0, (scaled.width() - int(r.width())) // 2)
            y = max(0, (scaled.height() - int(r.height())) // 2)
            p.drawPixmap(int(r.left()), int(r.top()), scaled.copy(x, y, int(r.width()), int(r.height())))
        else:
            p.fillRect(r, QColor(255, 255, 255, 20))
            draw_glyph(p, r, "image", 24, QColor(244, 242, 238, 170))
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self._current:
            p.setPen(QPen(QColor(255, 255, 255, 245), 2.2))
        elif self._hover:
            p.setPen(QPen(QColor(255, 255, 255, 150), 1.6))
        else:
            p.setPen(QPen(QColor(255, 255, 255, 46), 1.0))
        p.drawPath(path)
        if self._current:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 240))
            p.drawEllipse(QPointF(r.right() - 13, r.top() + 13), 8, 8)
            draw_glyph(p, QRectF(r.right() - 21, r.top() + 5, 16, 16), "check", 9, QColor(INK))
        p.end()


class WallpapersPage(Pane):
    def __init__(self, ctx, parent=None, W=456, H=268):
        super().__init__(ctx, parent, W, H)
        self.title_lbl = lbl(self, "Wallpapers", 14.5, QFont.Weight.DemiBold)
        self.title_lbl.setGeometry(0, 0, 96, 24)
        self.folder_lbl = lbl(self, "", 9.8, color=MUTED)
        self.folder_lbl.setGeometry(96, 2, W - 96 - 200, 20)

        self.next_btn = PillButton("Next", "ghost", self, height=24, font_size=10, pad=14)
        self.folder_btn = PillButton("Folder", "ghost", self, height=24, font_size=10, pad=14)
        self.picker_btn = PillButton("Desktop Picker", "ghost", self, height=24, font_size=10, pad=14)
        x = W
        for b in (self.next_btn, self.folder_btn, self.picker_btn):
            x -= b.width()
            b.move(x, 1)
            x -= 6
        self.next_btn.clicked.connect(self._next)
        self.folder_btn.clicked.connect(self._pick_folder)
        self.picker_btn.clicked.connect(self._desktop_picker)

        self.scroll, self.grid_holder, self.grid = None, None, None
        self._build_grid_area()

        self.empty = EmptyHint("image", "No wallpapers yet", "Drop images into Pictures\\Wallpapers or pick another folder", self)
        self.empty.setGeometry(0, 34, W, 160)

        self.fit_lbl = tracked_lbl(self, "FIT")
        self.fit_lbl.setGeometry(0, H - 60, 36, 16)
        self.rot_lbl = tracked_lbl(self, "ROTATE")
        self.rot_lbl.setGeometry(0, H - 30, 48, 16)

        self.fit_btns = {}
        self.rot_btns = {}
        self._layout_option_pills()
        self.fit_lbl.move(0, H - 60 + 4)
        self.rot_lbl.move(0, H - 30 + 4)

        ctx.wallpapers.changed.connect(self.refresh)
        self.refresh()

    def _build_grid_area(self):
        if self.scroll is not None:
            self.scroll.setParent(None)
            self.scroll.deleteLater()
        self.scroll = QScrollArea(self)
        self.scroll.setGeometry(0, 32, self.W, 166)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:none;} "
                                  "QScrollArea>QWidget>QWidget{background:transparent;}")
        self.scroll.viewport().setStyleSheet("background: transparent;")
        self.grid_holder = QWidget()
        self.grid_holder.setStyleSheet("background: transparent;")
        self.grid = QGridLayout(self.grid_holder)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.scroll.setWidget(self.grid_holder)

    def _layout_option_pills(self):
        # create option pills once and position them on the two bottom rows
        W = self.W
        fit_names = ["Fill", "Fit", "Span", "Center", "Tile"]
        rot_names = ["Off", "15m", "1h", "1d"]
        x = 42
        for name in fit_names:
            b = PillButton(name, "ghost", self, height=24, font_size=9.6, pad=16)
            b.move(x, self.H - 60)
            b.clicked.connect(lambda checked=False, n=name: self._set_fit(n))
            self.fit_btns[name] = b
            x += b.width() + 5
            if x > W - 30:
                break
        x = 54
        for name in rot_names:
            b = PillButton(name, "ghost", self, height=24, font_size=9.6, pad=16)
            b.move(x, self.H - 30)
            b.clicked.connect(lambda checked=False, n=name: self._set_rot(n))
            self.rot_btns[name] = b
            x += b.width() + 5

    def _clear_grid(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def refresh(self):
        svc = self.ctx.wallpapers
        folder = svc.folder()
        imgs = svc.images()
        cur = str(self.ctx.settings.get("wallpaper_current") or "")
        base = os.path.basename(folder.rstrip("\\/")) or folder
        fm = QFontMetrics(self.folder_lbl.font())
        self.folder_lbl.setText(fm.elidedText(f"{base} · {len(imgs)} image{'s' if len(imgs) != 1 else ''}",
                                              Qt.TextElideMode.ElideMiddle, self.folder_lbl.width()))
        self.empty.setVisible(not imgs)
        self.scroll.setVisible(bool(imgs))
        if imgs:
            self._clear_grid()
            for i, p in enumerate(imgs[:60]):
                th = _WallpaperThumb(p, p == cur, self.grid_holder)
                th.clicked.connect(self._apply)
                self.grid.addWidget(th, i // 3, i % 3)
            self.scroll.verticalScrollBar().setValue(0)

        fit = str(self.ctx.settings.get("wallpaper_fit") or "Fill")
        for n, b in self.fit_btns.items():
            b.set_kind("primary" if n == fit else "ghost")
        rot = str(self.ctx.settings.get("wallpaper_rotation") or "Off")
        for n, b in self.rot_btns.items():
            b.set_kind("primary" if n == rot else "ghost")

    def _apply(self, path: str):
        if self.ctx.wallpapers.apply(path):
            self.toast("Wallpaper applied", "success")
        else:
            self.toast("Could not set the wallpaper", "warn")

    def _next(self):
        if not self.ctx.wallpapers.images():
            self.toast("No wallpapers found yet", "info")
            return
        self.ctx.wallpapers.next_wallpaper()

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Choose wallpaper folder", self.ctx.wallpapers.folder())
        if d:
            self.ctx.wallpapers.set_folder(d)
            self.refresh()

    def _desktop_picker(self):
        if not services.open_path("ms-settings:personalization-background"):
            self.toast("Could not open Windows wallpaper settings", "warn")

    def _set_fit(self, name: str):
        self.ctx.wallpapers.set_fit(name)
        self.toast(f"Wallpaper fit: {name}", "info")

    def _set_rot(self, name: str):
        self.ctx.wallpapers.set_rotation(name)
        self.toast(f"Wallpaper rotation: {'Off' if name == 'Off' else 'every ' + name}", "info")

    def on_show(self):
        self.refresh()


# ====================================================================== Memory
class _MemAppRow(QWidget):
    trimRequested = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pids = []
        self.setFixedHeight(38)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.name_lbl = lbl(self, "—", 11.5, QFont.Weight.DemiBold)
        self.name_lbl.setGeometry(12, 2, 150, 18)
        self.sub_lbl = lbl(self, "", 9.2, color=DIM)
        self.sub_lbl.setGeometry(12, 19, 150, 14)
        self.mem_lbl = lbl(self, "", 10.5, color=MUTED, align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, mono=True)
        self.mem_lbl.setGeometry(160, 0, 78, 38)
        self.trim_btn = PillButton("Trim", "ghost", self, height=24, font_size=9.6, pad=14)
        self.trim_btn.clicked.connect(lambda: self.trimRequested.emit(list(self._pids)))

    def set_data(self, app: dict):
        self._pids = list(app.get("pids") or [])
        name = str(app.get("name") or "App")
        count = int(app.get("count") or 1)
        self.name_lbl.setText(elide(QFontMetrics(self.name_lbl.font()), name, 150))
        self.sub_lbl.setText(f"{count} process{'es' if count != 1 else ''}" if count > 1 else "process")
        self.mem_lbl.setText(win_utils.human_size(app.get("memory") or 0))
        self.trim_btn.move(244, 7)

    def paintEvent(self, e):
        p = prep_painter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        paint_card(p, r, 12, QColor(255, 255, 255, 18))
        p.end()


class MemoryPage(Pane):
    ramCleaned = Signal(int, int)
    storageScanned = Signal(dict)
    tempCleaned = Signal(int, int)
    appsLoaded = Signal(list)

    def __init__(self, ctx, parent=None, W=456, H=276):
        super().__init__(ctx, parent, W, H)
        self._ram_busy = False
        self._temp_busy = False
        self._apps_busy = False
        self._storage = None

        # left column
        self.ring = Ring(self, 104, 9.0)
        self.ring.move(16, 4)
        self.ring.set_center("—", "used")
        self.used_lbl = lbl(self, "", 10.5, color=MUTED, align=Qt.AlignmentFlag.AlignCenter, mono=True)
        self.used_lbl.setGeometry(0, 112, 136, 18)
        self.free_lbl = lbl(self, "", 9.4, color=DIM, align=Qt.AlignmentFlag.AlignCenter)
        self.free_lbl.setGeometry(0, 130, 136, 16)
        self.clean_btn = PillButton("Clean RAM", "primary", self, height=30, font_size=11, min_width=136, pad=18)
        self.clean_btn.move(0, 152)
        self.clean_btn.clicked.connect(lambda: self._clean_ram(False))
        self.deep_btn = PillButton("Deep Clean", "ghost", self, height=28, font_size=10.4, min_width=136, pad=16)
        self.deep_btn.move(0, 188)
        self.deep_btn.clicked.connect(lambda: self._clean_ram(True))
        self.low_lbl = lbl(self, "Keep RAM low", 10, color=MUTED)
        self.low_lbl.setGeometry(0, 224, 90, 20)
        self.low_toggle = ToggleSwitch(bool(ctx.settings.get("keep_low_ram", False)), self)
        self.low_toggle.move(94, 222)
        self.low_toggle.toggled.connect(self._set_low)

        # right column: top apps
        self.apps_title = lbl(self, "Top memory apps", 11.5, QFont.Weight.DemiBold)
        self.apps_title.setGeometry(152, 0, 200, 20)
        self.refresh_btn = IconButton("refresh", 22, 11, self, tooltip="Refresh")
        self.refresh_btn.move(W - 24, -1)
        self.refresh_btn.clicked.connect(self._refresh_apps)
        self.rows = []
        for i in range(3):
            row = _MemAppRow(self)
            row.setGeometry(152, 24 + i * 42, 304, 38)
            row.trimRequested.connect(self._trim)
            row.setVisible(False)
            self.rows.append(row)

        # storage optimizer card
        self.card = GlassCard(self, radius=14)
        self.card.setGeometry(152, 152, 304, 120)
        self.store_title = lbl(self.card, "Storage optimizer", 11.5, QFont.Weight.DemiBold)
        self.store_title.setGeometry(12, 8, 200, 18)
        self.temp_lbl = lbl(self.card, "Temp files: not scanned", 10.4, color=MUTED)
        self.temp_lbl.setGeometry(12, 30, 280, 18)
        self.storage_free_lbl = lbl(self.card, "Free on C: —", 9.4, color=DIM)
        self.storage_free_lbl.setGeometry(12, 48, 280, 16)
        self.scan_btn = PillButton("Scan", "ghost", self.card, height=26, font_size=10, pad=18)
        self.scan_btn.move(12, 82)
        self.scan_btn.clicked.connect(self._scan_storage)
        self.temp_btn = PillButton("Clean temp", "primary", self.card, height=26, font_size=10, pad=18)
        self.temp_btn.move(12 + self.scan_btn.width() + 8, 82)
        self.temp_btn.clicked.connect(self._clean_temp)

        self.ramCleaned.connect(self._on_ram_done)
        self.storageScanned.connect(self._on_storage_scanned)
        self.tempCleaned.connect(self._on_temp_done)
        self.appsLoaded.connect(self._apply_apps)

        self._timer = QTimer(self)
        self._timer.setInterval(2500)
        self._timer.timeout.connect(self._refresh_ram)
        self._refresh_ram()
        self._refresh_apps()

    def _refresh_ram(self):
        try:
            import psutil
            vm = psutil.virtual_memory()
            pct = float(vm.percent)
            self.ring.set_value(pct / 100.0)
            self.ring.set_center(f"{pct:.0f}%", "used")
            gb = 1024 ** 3
            self.used_lbl.setText(f"{vm.used / gb:.1f} / {vm.total / gb:.1f} GB")
            self.free_lbl.setText(f"{vm.available / gb:.1f} GB free")
        except Exception:
            pass

    def _refresh_apps(self):
        # Enumerating every process' working set takes ~0.5-0.9 s on Windows, so
        # never do it on the UI thread (it would stall the tab-switch animation).
        if self._apps_busy:
            return
        self._apps_busy = True

        def work():
            try:
                apps = services.MemoryService.top_apps(3)
            except Exception:
                apps = []
            try:
                self.appsLoaded.emit(apps)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="WinNotchMemApps").start()

    def _apply_apps(self, apps):
        self._apps_busy = False
        for i, row in enumerate(self.rows):
            if i < len(apps):
                row.set_data(apps[i])
                row.setVisible(True)
            else:
                row.setVisible(False)

    def _trim(self, pids: list):
        try:
            n = services.MemoryService.trim_pids(pids)
            self.toast(f"Trimmed {n} process{'es' if n != 1 else ''}", "success")
        except Exception:
            self.toast("Could not trim that app", "warn")
        QTimer.singleShot(250, self._refresh_apps)
        QTimer.singleShot(250, self._refresh_ram)

    def _set_busy_buttons(self):
        self.clean_btn.set_active(not self._ram_busy)
        self.deep_btn.set_active(not self._ram_busy)
        self.temp_btn.set_active(not self._temp_busy)
        self.scan_btn.set_active(not self._temp_busy)

    def _clean_ram(self, deep: bool):
        if self._ram_busy:
            return
        self._ram_busy = True
        self._set_busy_buttons()
        self.toast("Deep cleaning memory…" if deep else "Cleaning memory…", "info")

        def work():
            try:
                trimmed, freed = services.MemoryService.clean_ram(deep)
            except Exception:
                trimmed, freed = 0, 0
            try:
                self.ramCleaned.emit(int(trimmed), int(freed))
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="WinNotchMemClean").start()

    def _on_ram_done(self, trimmed: int, freed: int):
        self._ram_busy = False
        self._set_busy_buttons()
        self.toast(f"RAM cleaned · {win_utils.human_size(freed)} freed · {trimmed} trimmed", "success")
        self._refresh_ram()
        self._refresh_apps()

    def _scan_storage(self):
        if self._temp_busy:
            return
        self._temp_busy = True
        self._set_busy_buttons()
        self.temp_lbl.setText("Scanning temp folders…")

        def work():
            try:
                data = services.MemoryService.scan_storage()
            except Exception:
                data = {}
            try:
                self.storageScanned.emit(data)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="WinNotchStorageScan").start()

    def _on_storage_scanned(self, data: dict):
        self._temp_busy = False
        self._set_busy_buttons()
        self._storage = data or {}
        b = int(self._storage.get("bytes") or 0)
        files = int(self._storage.get("files") or 0)
        free = int(self._storage.get("free") or 0)
        self.temp_lbl.setText(f"Temp files: {win_utils.human_size(b)} · {files:,} files")
        self.storage_free_lbl.setText(f"Free on C: {win_utils.human_size(free)}")

    def _clean_temp(self):
        if self._temp_busy:
            return
        self._temp_busy = True
        self._set_busy_buttons()
        self.toast("Cleaning temp files…", "info")

        def work():
            try:
                freed, removed = services.MemoryService.clean_temp()
            except Exception:
                freed, removed = -1, 0
            try:
                self.tempCleaned.emit(int(freed), int(removed))
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="WinNotchTempClean").start()

    def _on_temp_done(self, freed: int, removed: int):
        self._temp_busy = False
        self._set_busy_buttons()
        if freed < 0:
            self.toast("Could not clean temp files", "warn")
        else:
            self.toast(f"Freed {win_utils.human_size(freed)} · {removed} files removed", "success")
        QTimer.singleShot(150, self._scan_storage)

    def _set_low(self, on: bool):
        self.ctx.settings["keep_low_ram"] = bool(on)
        try:
            self.ctx.save_settings()
        except Exception:
            pass
        self.toast("Keep RAM low enabled" if on else "Keep RAM low disabled", "info")

    def on_show(self):
        self._refresh_ram()
        self._refresh_apps()
        self._timer.start()

    def on_hide(self):
        self._timer.stop()
