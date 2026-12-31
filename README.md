<p align="center">
  <img src="assets/winnotch_256.png" width="112" alt="WinNotch icon">
</p>

<h1 align="center">WinNotch</h1>
<p align="center"><em>A MacBook-style notch / Dynamic Island for Windows — OpenPixel Liquid Glass edition.</em></p>

WinNotch is a frameless, always-on-top frosted-glass pill that sits flush with the top edge of
your display — right where a MacBook's camera notch would be. Move your pointer over it and it
unfolds into a Liquid Glass control panel with a live blurred view of the desktop behind it,
an icon-only 19-tab bar and the full OpenPixel feature set: media, web apps, notifications, chat,
shelf, clipboard, widgets, system controls, launcher, calls, phone deck, terminal, GitHub,
AI chat & usage, Discord, files, wallpapers and memory.

Built with Python + PySide6 (Qt 6), custom-painted UI, Pillow, psutil, pycaw, WinRT (SMTC media
and Windows notifications), requests and qrcode.

---

## Highlights

| | |
|---|---|
| **19 icon tabs** | Icon-only top bar (hover an icon for its name) with per-tab card sizes; the notch grows / shrinks smoothly when you switch tabs. The gear at the right opens the menu. |
| **Liquid Glass** | Self-rendered capture + blur of the desktop behind the panel, adaptive legibility veil, gradient liquid rim, large rounded bottom corners, flush top and soft shadow. |
| **Music** | Album art, title / artist, animated visualizer, waveform seek bar, play · pause · previous · next, mute, loop, palette, lyrics info, fullscreen open, source strip. |
| **Web** | Quick-launch web apps (YT Music, YouTube, Spotify) as chromeless Edge / Chrome `--app` windows, plus your own sites and a **PC Deck** toggle. |
| **Notifications** | Windows toast history via WinRT `UserNotificationListener` — grouped by app, dismiss one, **Clear all**, unread dot on the tab icon. |
| **Chat** | Stream chat overlay switch with on-notch status and helper text. |
| **Shelf** | Drag files or folders anywhere onto the notch to pin them; **Copy**, **Send to phone**, reveal, remove. Only paths are stored. |
| **Clipboard** | Keeps recent text / link / code / colour / image clips with filter chips (All · Text · Images · Snippets); click to copy again, **Clear**. |
| **Widgets** | Clock / date, network speed, month calendar and countdown cards in Tabs or Grid mode; pin a card for the detail view; built-in reminders. |
| **Controls** | Brightness & volume sliders, Wi-Fi, Bluetooth, Night light, Focus, Sound and Mic tiles, power modes (Battery / Balanced / Performance), **Easy Snap** and **Volume Mixer** sub-pages. |
| **Launcher** | Screenshot, Snip, Record (animated GIF) tiles, **Add shortcut** apps, and a Recents strip of your latest captures. |
| **Calls** | Live microphone ring (click to mute), **Speakers Test** tone, live mic level, **Check camera**. |
| **Phone Deck** | Turns your phone into a remote for this PC over local Wi-Fi: media, trackpad, apps, volume, screenshot, lock and sleep. Built-in HTTP server (`:47825`), fresh per-session pairing code and QR. |
| **Terminal** | Built-in multi-tab command line with PowerShell / CMD / folder tabs. |
| **GitHub** | Contribution graph for the year with repo list and stats. |
| **AiChat** | Chat with Claude, ChatGPT, Gemini or Freebuff (local Ollama/CLI) using **your own** API keys or local CLI login; **See Screen** attaches a screenshot for one message; **Connect** stores keys encrypted per Windows user. |
| **AiUsage** | Today / 7 days / all-time usage and cost cards scanned from installed AI CLIs. |
| **Discord** | Local IPC RPC via your Discord application's Client ID (+ optional token): quick-join voice channels from the notch. |
| **Files** | File browser starting in Pictures: back / up / home / refresh / reveal, open folders, reveal files in Explorer. |
| **Wallpapers** | Point at a folder of images (`Pictures\Wallpapers` by default), pick one for the desktop, choose Fit / Fill / Span / Center / Tile and rotation Off / 15m / 1h / 1d. |
| **Memory** | RAM ring, **Clean RAM** / **Deep Clean**, **Keep RAM low**, top memory apps with per-app **Trim**, and a storage optimizer that scans / cleans temp files. |
| **Toasts & tray** | Floating toast pills under the notch and a system-tray menu with every action. |

---

## Liquid Glass look

The glass is produced in `glass.py` and painted by `notch.py`:

- when the notch opens (or moves to another display) it captures the desktop behind the panel area,
  blurs and saturates it, and stores a fixed 680×390 backdrop used by every tab size;
- the notch silhouette is a top-flush shape with 18 px collapsed / 36 px open bottom radii; the
  blurred capture is clipped to it and an **adaptive scrim** keeps text legible over bright content;
- a 1.05 px gradient **liquid border rim** outlines the shape, with a soft drop shadow outside;
- the collapsed pill shows battery, clock and a media equalizer in neutral off-white glass;
- the top tab bar is icon-only, with badges (notifications dot, mic status pill) and in-widget hover
  labels (no native tooltip windows that could steal clicks);
- if screen capture is unavailable a dark Liquid Glass gradient is used instead.

---

## Launch it

Any of these starts WinNotch (no console window when started with `pythonw.exe`):

- **Desktop shortcut** — double-click **WinNotch** on your desktop.
- **`WinNotch.vbs`** — double-click in the WinNotch folder.
- **Command line**:

  ```powershell
  pythonw.exe C:\path\to\WinNotch\main.py
  ```

WinNotch is **single-instance**: launching it again while it is already running pops the existing
notch open. To quit, use **Quit WinNotch** in the tray menu, the gear menu or right-click menu.

### Demo mode

Want to see the media UI without playing anything? Start with `WINNOTCH_DEMO=1`:

```powershell
$env:WINNOTCH_DEMO = "1"
python.exe C:\path\to\WinNotch\main.py
```

This swaps the real SMTC media service for four simulated tracks with generated album art.

### Build a standalone Windows executable

Prebuilt `WinNotch.exe` files are attached to the GitHub **Releases** page (single-file, no Python
required). To build one from source:

```powershell
pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --clean WinNotch.spec
```

The result is `dist\WinNotch.exe`. The executable is unsigned, so Windows SmartScreen may show an
"unknown publisher" warning on first launch. User settings and logs still live in
`%APPDATA%\WinNotch`.

---

## Using the notch

- **Hover** over the pill to unfold it. Move the pointer away and it tucks itself back after ~0.4 s.
- **Click** to pin it open while you interact — a pinned panel waits ~1.1 s after the pointer leaves
  (and stays open while you drag a slider, hold the mouse, or have a menu / overlay open).
- **Esc** closes it immediately and keeps it closed until the pointer leaves the notch area.
- **Right-click** the notch (or click the gear at the end of the tab bar) for the menu.
- **Drag & drop** files / folders anywhere onto the notch — it opens the **Shelf** tab and adds them.
- Clicking the tray icon opens the notch pinned.
- Click a tab icon to switch panes; the card animates between tab sizes (492 wide by default, 640
  for Terminal, 680 for GitHub).

### Keyboard (while the notch is open)

| Key | Action |
|---|---|
| `Space` | Play / pause |
| `←` / `→` | Seek back / forward 5 seconds |
| `Esc` | Close the notch |

### The 19 tabs (official order)

| Tab | Card | What's inside |
|---|---|---|
| **Music** | 492×178 | Art, title/artist, visualizer, waveform seek, transport, mute, loop, lyrics/palette info, fullscreen. |
| **Web** | 492×248 | Quick-launch web apps, add custom sites, PC Deck toggle. |
| **Notifications** | 492×262 | Windows toast history grouped by app, dismiss / clear, access status. |
| **Chat** | 492×172 | Stream chat overlay start/stop. |
| **Shelf** | 492×212 | Drag-and-drop file shelf with copy / phone / delete. |
| **Clipboard** | 492×228 | Clipboard history with filter chips. |
| **Widgets** | 492×228 | Clock, network, calendar, countdown cards; tabs/grid view; reminders. |
| **Controls** | 492×238 | Sliders, quick toggles, power mode, Easy Snap, Volume Mixer. |
| **Launcher** | 492×192 | Screenshot / Snip / Record, app shortcuts, recent captures. |
| **Calls** | 492×204 | Mic ring, speaker test, live level, camera check. |
| **Phone Deck** | 492×218 | Local remote-control server, pairing QR / code, connected phones. |
| **Terminal** | 640×390 | Multi-tab PowerShell / CMD command line. |
| **GitHub** | 680×296 | Contribution graph, repos and stats. |
| **AiChat** | 492×344 | Multi-provider AI chat with optional screen capture. |
| **AiUsage** | 492×308 | Usage & cost cards for installed AI CLIs. |
| **Discord** | 492×268 | Local Discord RPC setup and quick-join channels. |
| **Files** | 492×300 | File browser rooted at Pictures. |
| **Wallpapers** | 492×300 | Folder browser, apply to desktop, fit mode, rotation. |
| **Memory** | 492×308 | RAM ring, cleaners, top apps, temp/storage optimizer. |

### Feature notes

- **Web apps** open through Microsoft Edge or Chrome with `--app=<url>` (chromeless window).
- **Notifications** use the WinRT `UserNotificationListener`; if Windows has notification access
  disabled the pane explains it and shows an empty state.
- **Phone Deck** serves a small web app on `http://<this PC's LAN IP>:47825/` (it binds only that
  LAN address, not `0.0.0.0`). Open it on a phone on the same Wi-Fi, enter the pairing code shown in
  the pane (or scan the QR) and use media, trackpad, apps, volume, screenshot, lock and sleep
  buttons. Stop it from the tray menu or the pane.
  - **Pairing code:** a new random 6-digit code is generated with the OS CSPRNG every time Phone
    Deck starts and is never written to disk. Restarting Phone Deck invalidates the old code;
    re-enter the new code on your phone.
  - **Lockout:** after 5 failed attempts from one phone IP, that IP is blocked for 60 seconds
    (HTTP 429), including attempts with the correct code during the lockout. Failed attempts are
    logged with IP/count only, never the guessed code.
  - **Requests:** state-changing commands use `POST /api/action` only (`GET` returns 405) and
    require a JSON body, the `X-WinNotch: 1` header, a same-origin `Origin` when sent by a browser,
    and a 4 KB size limit. Actions, app names and mouse-move amounts are allow-listed/range-checked.
    Responses include `Content-Security-Policy`, `X-Frame-Options: DENY`,
    `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.
  - **Transport:** the server is plain HTTP on your local network (no TLS). Use it only on trusted
    home/work Wi-Fi — do not expose port `47825` to the internet or use it on public Wi-Fi.
- **Launcher → Record** captures the screen with Pillow and writes an animated GIF to
  `Pictures\WinNotch`.
- **AiChat** supports Claude / ChatGPT / Gemini using your own API keys, or local Ollama / local
  CLI via Freebuff and CLI fallback. **Connect** manages keys; **See Screen** attaches the current
  screen to your next cloud message only. See **AI providers, API keys & privacy** below.
- **Discord** talks to the local Discord desktop app over its IPC pipe using your own application
  Client ID (optional token for full voice control). Enter them in the Discord tab and **Save &
  Connect**. The optional Discord token is encrypted with Windows DPAPI like the AI keys.
- **Wallpapers** uses the images in the chosen folder (default `Pictures\Wallpapers`) — WinNotch
  ships no bundled wallpapers.
- **Memory → Clean RAM / Deep Clean** trims process working sets; **Scan / Clean temp** totals and
  removes temp files. **Keep RAM low** is a reminder preference.

### AI providers, API keys & privacy

WinNotch ships with **no API keys** and has no shared, default, fallback or server-side keys. Each
user enters their own key in the **AiChat** tab with **Connect** (a masked password-style dialog for
the selected provider: Claude → Anthropic, ChatGPT → OpenAI, Gemini → Google).

- **Keys are per Windows user and per installation.** They are stored in
  `%APPDATA%\WinNotch\settings.json`, which Windows keeps separate for each Windows account.
  Nothing is synced, proxied or shared between installations, and no WinNotch server exists.
- **Encrypted at rest with Windows DPAPI.** Before writing settings, `api_keys` values and
  `discord_access_token` are encrypted with `CryptProtectData` (Windows Data Protection API), tied
  to the current Windows user and PC. A copied `settings.json` cannot be decrypted by another
  Windows account or machine — decryption fails closed to empty, so no other key is used. Existing
  plaintext values migrate to encrypted form automatically the next time settings are saved. The
  live settings stay in memory so the selected provider works while the app runs.
- **Fail closed.** If Windows DPAPI encryption fails, WinNotch refuses to write the settings file
  (the old file stays intact, no plaintext key is ever written). The AI chat still reports the
  failure: the key remains usable in memory for the current session only and a toast tells you it
  could not be encrypted on disk.
- **Cloud providers (bring your own key, pay your own bill).** Claude, ChatGPT and Gemini requests
  go directly from your PC over HTTPS to the official provider APIs; keys are sent in request
  headers (`x-api-key`, `Authorization: Bearer`, `x-goog-api-key`), never in URLs. The prompt, up to
  the last 10 chat turns, and an attached screenshot (if **See Screen** was used) are sent to the
  provider you selected. Usage is billed by that provider to **your own account/key** — WinNotch
  has no billing, credits or shared key. AI error messages are scrubbed of stored keys, `key=…`
  values and `Bearer …` tokens before being shown, and keys are not written to the app log.
- **Local options (Freebuff).** Freebuff needs no account: it tries a local Ollama server at
  `http://127.0.0.1:11434` (using the model set in **Connect**, or the first installed model) and
  otherwise falls back to an installed local `claude` CLI if present. Local Ollama never receives
  a screen capture. Claude and Gemini also fall back to their locally installed CLI (`claude -p` /
  `gemini -p`) when no API key is set, using that CLI's own local login. CLI fallbacks run only on
  your PC; they are not reachable from the Phone Deck or network.
- **See Screen cleanup.** **See Screen** captures the full display to
  `%TEMP%\winnotch_ai_screen.png` and attaches it to the next message only. The temporary file is
  deleted after the provider request finishes (success or failure), and also if you cancel the
  attachment by toggling **See Screen** off, press **Clear**, or a capture fails.
- **Clipboard note.** Pasting a key into **Connect** can leave it in WinNotch's in-memory Clipboard
  history for that session; click **Clear** in the Clipboard tab afterwards if you want it removed
  from the UI. (Clipboard history is not written to disk unless you pin a snippet.)

### Screenshots

- **Region** — the notch hides, the screen dims, drag a rectangle (Esc or right-click cancels); the
  crop is copied to the clipboard and saved.
- **Window** — captures the window that was active before you opened the notch.
- **Full screen** — captures the primary display.

Every capture is copied to the clipboard **and** saved as a PNG in
`<Pictures>\WinNotch\Screenshot_YYYY-MM-DD_HH-MM-SS.png`.

### Menu options

| Item | What it does |
|---|---|
| **Expand WinNotch** | Opens the notch pinned. |
| **Open tab ▸** | Jump straight to any of the 19 tabs. |
| **✓ Expand on hover** | Toggle hover-to-open. Off = click the notch (or tray icon) to open. |
| **✓ Start with Windows** | Adds / removes WinNotch from `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`. |
| **Move to next display** | Cycles the notch through connected monitors (remembers the chosen screen). |
| **Start / Stop Phone Deck** | Toggles the local remote-control server. |
| **Show Phone Deck QR…** | Opens the Phone Deck tab and shows the pairing QR. |
| **Start / Stop recording (GIF)** | Records the screen to an animated GIF in `Pictures\WinNotch`. |
| **Take full / region screenshot** | Starts a capture right away. |
| **Clear notifications** | Clears all Windows toasts from the notification listener. |
| **Quit WinNotch** | Saves settings, stops services, removes the tray icon and exits. |

---

## Files & data

| Path | Purpose |
|---|---|
| WinNotch folder | Application source. |
| `main.py` | Entry point: `AppContext`, service wiring, tray, menu, single-instance server, phone actions. |
| `notch.py` | The notch window: Liquid Glass painting, per-tab sizing, tab bar/stack, pointer logic, drag & drop, media glue. |
| `glass.py` | Frosted-glass backdrop: capture, blur, saturation, adaptive scrim and draw. |
| `theme.py` | OpenPixel palette, Geist / Geist Mono font registration, glyph map, shared QSS, liquid rim helpers. |
| `widgets.py` | Reusable custom-painted widgets (PillButton, IconButton, sliders, WaveSeekSlider, Visualizer, TopTabBar, EmptyHint, Toast, …). |
| `pane_kit.py` | Pane base class, rings, vertical sliders, toggle tiles, stat cards, heatmap, dialogs, layout helpers. |
| `pages.py` | Tab specs (`TAB_SPECS`) and card specs (`PAGE_SPECS`) + re-exports of all 19 panes. |
| `pages_a.py` | Music, Web, Notifications, Chat panes. |
| `pages_b.py` | Shelf, Clipboard panes. |
| `pages_c.py` | Widgets pane (cards, reminders, countdown). |
| `pages_d.py` | Controls, Launcher panes. |
| `pages_e.py` | Calls, Phone Deck panes. |
| `pages_extra.py` | Terminal, GitHub, AiChat, AiUsage, Discord, Files, Wallpapers, Memory panes. |
| `services.py` | Feature backends: WebLauncher, GifRecorder, NotificationService, MicMonitor, AudioTest, PhoneDeckService, GitHubService, AIUsageService, AIChatService, DiscordService, MemoryService, WallpaperService. |
| `media.py` | Windows SMTC media service (background asyncio thread) and `WINNOTCH_DEMO` simulator. |
| `capture.py` | Screen / window capture helpers and the region-select overlay. |
| `models.py` | Clipboard history and shelf models. |
| `win_utils.py` | Settings, logging, volume, brightness, Wi-Fi, autostart, monitor helpers, formatting. |
| `assets\fonts\` | Bundled Geist and Geist Mono fonts. |
| `assets\winnotch.ico`, `assets\winnotch_256.png` | App / shortcut / tray icon. |
| `WinNotch.vbs` | Silent launcher. |
| `requirements.txt` | Python packages used by WinNotch. |
| `%APPDATA%\WinNotch\settings.json` | Saved settings (hover, screen, shelf, web sites, wallpapers, phone deck, …). AI API keys and the Discord token are DPAPI-encrypted per Windows user; no Phone Deck pairing code is stored. |
| `%APPDATA%\WinNotch\winnotch.log` | Runtime log (startup, errors). Check first if something misbehaves. |
| `<Pictures>\WinNotch\` | Saved screenshots and GIF recordings. |

---

## Requirements

- Windows 10 / 11 (64-bit, tested on Windows 11 with a 125 % scaled 1920×1080 display).
- Python 3.14 (64-bit) with `pythonw.exe` available (on PATH or via the path in `WinNotch.vbs`).
- Python packages: `PySide6-Essentials`, `Pillow`, `psutil`, `pycaw`, `comtypes`, `requests`,
  `qrcode`, `winrt-Windows.Media.Control`, `winrt-Windows.Storage.Streams`,
  `winrt-Windows.UI.Notifications`, `winrt-Windows.UI.Notifications.Management`.

## Notes & limitations

- **Media** uses Windows System Media Transport Controls, so any app that shows in the media flyout
  (Spotify, browsers, Media Player, …) works. Some apps don't expose seek/next/previous; those
  controls disable themselves.
- **Volume** controls the default playback device (pycaw); **Brightness** needs a laptop panel that
  supports WMI brightness. Both act in the background so the UI never blocks.
- **Wi-Fi** is read with `netsh wlan show interfaces`; Ethernet-only machines show "Not connected".
- **Glass backdrop** refreshes each time the notch opens, moves to another display or starts; while
  a pinned panel stays open the blurred snapshot is still (scrolling windows behind it won't ripple
  live). The collapsed pill and visible toasts are patched out of the capture so the notch never
  blurs itself.
- **Heavy work stays off the UI thread**: notifications, microphone level, memory top-apps, storage
  scans, GitHub/AI usage, wallpapers and temp cleaning run in background threads.
- **Web apps** require Microsoft Edge or Google Chrome installed; otherwise the URL opens in the
  default browser.
- **Phone Deck** binds only your PC's LAN IP on port `47825` (not `0.0.0.0`), requires a fresh
  per-session pairing code, and locks out an IP for 60 s after 5 failed attempts. It is still
  plain HTTP with no TLS — use it on trusted Wi-Fi only.
- The notch is an always-on-top tool window; full-screen exclusive games may cover it.
- Screen captures use Pillow's `ImageGrab` in physical pixels; the region overlay converts correctly
  for display scaling and multi-monitor layouts.
