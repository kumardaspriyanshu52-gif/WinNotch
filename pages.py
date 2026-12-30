"""OpenPixel-style feature panes for WinNotch.

All 19 panes are defined across the ``pages_*`` modules and re-exported here,
along with the ordered ``TAB_SPECS`` (icon-only top tab bar) and
``PAGE_SPECS`` (per-tab card geometry + pane class).

``card_w`` / ``card_h`` are the full expanded card dimensions (top tab bar
included). The pane widget itself lives in the card body, so its size is
``(card_w - 36, card_h - 32)``.
"""
from __future__ import annotations

from pages_a import ChatPage, MusicPage, NotificationsPage, WebPage
from pages_b import ClipboardPage, ShelfPage
from pages_c import WidgetsPage
from pages_d import ControlsPage, LauncherPage
from pages_e import CallsPage, PhoneDeckPage
from pages_extra import (
    AiChatPage, AiUsagePage, DiscordPage, FilesPage, GitHubPage, MemoryPage,
    TerminalPage, WallpapersPage,
)

# Official OpenPixel tab order: (key, glyph spec, label).
# A glyph spec is either an ICON key or ("brand", brand_kind).
TAB_SPECS = [
    ("music", "music", "Music"),
    ("web", "globe", "Web"),
    ("notifications", "bell", "Notifications"),
    ("chat", "message", "Chat"),
    ("shelf", "folder", "Shelf"),
    ("clipboard", "copy", "Clipboard"),
    ("widgets", "grid", "Widgets"),
    ("controls", "sliders", "Controls"),
    ("launcher", "grip", "Launcher"),
    ("calls", "headphones", "Calls"),
    ("phone", "phone", "Phone Deck"),
    ("terminal", "terminal", "Terminal"),
    ("github", ("brand", "github"), "GitHub"),
    ("aichat", ("brand", "chatgpt"), "AI Chat"),
    ("aiusage", "cpu", "AI Usage"),
    ("discord", ("brand", "discord"), "Discord"),
    ("files", "files", "Files"),
    ("wallpapers", "image", "Wallpapers"),
    ("memory", "bolt", "Memory"),
]

TAB_KEYS = [t[0] for t in TAB_SPECS]

# key -> (label, card_w, card_h, page_cls)
PAGE_SPECS = {
    "music": ("Music", 492, 178, MusicPage),
    "web": ("Web", 492, 248, WebPage),
    "notifications": ("Notifications", 492, 262, NotificationsPage),
    "chat": ("Chat", 492, 172, ChatPage),
    "shelf": ("Shelf", 492, 212, ShelfPage),
    "clipboard": ("Clipboard", 492, 228, ClipboardPage),
    "widgets": ("Widgets", 492, 228, WidgetsPage),
    "controls": ("Controls", 492, 238, ControlsPage),
    "launcher": ("Launcher", 492, 192, LauncherPage),
    "calls": ("Calls", 492, 204, CallsPage),
    "phone": ("Phone Deck", 492, 218, PhoneDeckPage),
    "terminal": ("Terminal", 640, 390, TerminalPage),
    "github": ("GitHub", 680, 296, GitHubPage),
    "aichat": ("AI Chat", 492, 344, AiChatPage),
    "aiusage": ("AI Usage", 492, 308, AiUsagePage),
    "discord": ("Discord", 492, 268, DiscordPage),
    "files": ("Files", 492, 300, FilesPage),
    "wallpapers": ("Wallpapers", 492, 300, WallpapersPage),
    "memory": ("Memory", 492, 308, MemoryPage),
}

__all__ = [
    "TAB_SPECS", "TAB_KEYS", "PAGE_SPECS",
    "MusicPage", "WebPage", "NotificationsPage", "ChatPage", "ShelfPage",
    "ClipboardPage", "WidgetsPage", "ControlsPage", "LauncherPage", "CallsPage",
    "PhoneDeckPage", "TerminalPage", "GitHubPage", "AiChatPage", "AiUsagePage",
    "DiscordPage", "FilesPage", "WallpapersPage", "MemoryPage",
]
