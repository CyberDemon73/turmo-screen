<div align="center">

<img src="docs/images/logo.png" alt="Turmo Screen logo" width="128" height="128">

# Turmo Screen

**Turn a cheap 3.5″ USB smart screen into a live dashboard for your AI agents, a tiny living world, a clock, a GIF player and more.**

A cross-platform desktop app with a proper window, live preview and tray icon —
for **Windows**, **macOS** and **Linux**.

![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows&logoColor=white)
![macOS](https://img.shields.io/badge/macOS-supported-000000?logo=apple&logoColor=white)
![Linux](https://img.shields.io/badge/Linux-supported-FCC624?logo=linux&logoColor=black)
![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)
![Qt](https://img.shields.io/badge/GUI-PySide6%20%2F%20Qt%206-41CD52?logo=qt&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-blue)

<img src="docs/images/hero.png" alt="Turmo Screen showing the Claude Code token dashboard and an analog clock" width="100%">

</div>

---

## Contents

- [Highlights](#highlights)
- [Display modes](#display-modes)
- [The app](#the-app)
- [Supported hardware](#supported-hardware)
- [Platform support](#platform-support)
- [Installation](#installation)
- [Usage](#usage)
- [Performance](#performance)
- [How it works](#how-it-works)
- [Project structure](#project-structure)
- [Adding your own mode](#adding-your-own-mode)
- [Troubleshooting](#troubleshooting)
- [License](#license)
- [Acknowledgements](#acknowledgements)

---

## Highlights

- 🧠 **Live AI trackers** — Claude Code and opencode side by side: tokens by type, models, burn rate, 7-day chart, and for opencode also speed, time to first token, tools, errors and an estimated value. Read from local files; message text is never used.
- 🥊 **Agents on stage** — a tug-of-war between the two (AI Arena), a banner on the screen when one finishes, and an optional spotlight that switches to whichever is working.
- 🌍 **Living screens** — *Little World* follows your real time of day, moon phase and processor load, and grows a forest out of today's tokens. In *Token Reef* every AI model is a fish. *Code Rain* hides your own words.
- 🖥️ **19 display modes** in five groups, each with a landscape and a portrait layout.
- ⚡ **60 updates per second** — a driver that sends small slices 60 times a second, most visible changes first, timed by the screen's own receipts.
- 🎞 **Fluid GIFs** — removes GIF flicker, computes in-between frames by following the motion, and picks the biggest size your screen can keep up with.
- 🎛️ **Deep screen control** — brightness, power, warmth, contrast, saturation, grayscale, invert, mirror, frame-rate cap, freeze, periodic full refresh, night schedule and firmware reboot.
- 🪟 **A real desktop app** — live gallery of all modes, search, a Ctrl+K command palette, live preview, drag-and-drop photos and GIFs, tray / menu-bar icon, start at login, auto-reconnect when the screen is unplugged.
- 🌍 **Cross-platform** — one Python codebase for Windows, macOS and Linux, packaged as a native `.exe` / `.app` with PyInstaller.

---

## Display modes

<p align="center">
  <img src="docs/images/modes-landscape.png" alt="All display modes in landscape" width="100%">
</p>

| Mode | What it shows |
|---|---|
| ✳ **Claude Tokens** | Tokens used today (input, output, cache write, cache read), messages, the current 5-hour window with time to reset, burn rate per minute and the last 7 days. The spark animates while Claude Code is working and breathes when idle. |
| 🤖 **OpenCode** | The same for opencode, in five views: dashboard, models, activity (hours, tools, errors), a robot typing tokens, and OpenCode Go plan limits (optional). |
| 🥊 **AI Arena** | Claude and opencode pull a rope; the flag moves towards whoever used more tokens today, per minute, or in replies. |
| 🌍 **Little World** | A landscape with your real sunrise, sunset and moon. Rain and storms come with processor load, the forest grows with today's tokens, and both agents go for a walk while they work. |
| 🐠 **Token Reef** | Every model used today is a fish, sized by its tokens. Warm colours are Claude's, cool ones opencode's. |
| 🌧 **Code Rain** | Falling code with your own words hidden in it. |
| 🕐 **Clock** | An analog clock in the style of the macOS Clock widget with a smooth sweeping second hand, or a large lock-screen-style digital clock. Dark and light themes, 12/24-hour. |
| ✅ **Tasks** | A to-do list in the style of Apple Reminders — add tasks, tick them off, reorder by dragging, six accent colors, dark/light theme, progress counter. |
| 🖼 **Photo** | A single photo or a slideshow, cropped to fill or fitted on a blurred backdrop. |
| 🎞 **GIF** | Animated GIF / WebP / PNG. *Smart* size with *Fluid* (in-between frames), *Balanced* or *Big picture* motion, optional blurred backdrop, speed control and several GIFs in rotation. |
| ⏳ **Timer** | Countdown with a progress ring and presets. Flashes, beeps and sends a notification when time is up. |
| ⏱ **Stopwatch** | Stopwatch with laps; fastest and slowest laps highlighted. |
| 📊 **System** | CPU, memory, network and disk usage with live graphs. |
| 💬 **Message** | Your own text, auto-sized to fill the screen — "In a meeting", "Do not disturb"… |
| 📅 **Calendar** | This month at a glance, with countdowns to your own dates (deadlines, birthdays, trips; one-off or every year). |
| 🎯 **Focus** | Pomodoro timer: focus sessions, short breaks and a long break after a few rounds, with a count of the sessions finished today. |
| 📈 **Progress** | How far along the day (or your workday), week, month and year are, plus progress towards a goal date of your own. |
| 🧬 **Life** | Conway's Game of Life as an ambient screen: a fleet of spaceships (fast) or a random soup (busy, slower). Starts over by itself when the board settles. |
| 🪐 **Orbit** | A small solar system in motion, built around the panel's limits so it runs at a fluid 60 fps. |

### Live animation

<p align="center">
  <img src="docs/images/tokens-live.gif" alt="The Claude Tokens dashboard with the animated spark" width="540">
</p>

### Portrait

Every mode has a dedicated portrait layout — not a squeezed landscape one.

<p align="center">
  <img src="docs/images/modes-portrait.png" alt="Modes in portrait orientation" width="100%">
</p>

### Themes

<p align="center">
  <img src="docs/images/modes/clock.png" alt="Analog clock, dark theme" width="32%">
  <img src="docs/images/modes/clock_light.png" alt="Analog clock, light theme" width="32%">
  <img src="docs/images/modes/clock_digital.png" alt="Digital clock" width="32%">
</p>

---

## The app

A sidebar with the modes and a search box, a live preview of exactly what's on the screen, and the selected mode's
settings. **Gallery** shows every mode live; **Ctrl+K** opens the command palette (modes, brightness, orientation,
transitions…); **Ctrl+←/→** steps through the modes.
The top bar connects to the screen (auto-detected) and controls brightness, orientation and power.

<p align="center">
  <img src="docs/images/app-main.png" alt="Turmo Screen app window with the AI Arena mode" width="100%">
</p>

The gallery, with a live picture of every mode:

<p align="center">
  <img src="docs/images/app-gallery.png" alt="Turmo Screen app window with the gallery" width="100%">
</p>

The **Screen** page holds the deeper display controls:

<p align="center">
  <img src="docs/images/app-screen-settings.png" alt="Turmo Screen app window — Screen settings page" width="100%">
</p>

| Section | Options |
|---|---|
| **Picture** | Warmth, contrast, saturation, black & white, invert colors, mirror image |
| **Updates** | Max frame rate (1–60 fps), the transition between modes, full refresh every N minutes, freeze screen, black screen, redraw now |
| **Auto-rotate** | Switch between modes by itself every N seconds; tick the modes that take part |
| **AI agents** | Banner when Claude or opencode finishes a longer run; spotlight that switches to the one at work and back |
| **Night schedule** | Dim the screen or turn it off between two times |
| **Device** | Detected model, port, live data rate and fps, reboot screen |
| **App** | Start at login (tray only), keep running in the tray when closed, auto-connect on start, open the settings and log folder |

Closing the window keeps Turmo Screen running in the system tray (menu bar on macOS); quit from the tray icon.
All settings, tasks and playlists are saved automatically.

---

## Supported hardware

Turmo Screen drives 3.5″ **"Turing" / "UsbMonitor" smart screens** that use the *revision A* serial protocol —
small 320×480 IPS panels sold under many names as "PC case monitor", "AIDA64 sub-screen" or "Turing Smart Screen 3.5″".

| | |
|---|---|
| **USB ID** | `1a86:5722` (serial number `USB35INCHIPSV2`) |
| **Panel** | 3.5″ IPS, 320×480, RGB565 |
| **Connection** | USB serial (CDC-ACM) — `COMx` on Windows, `/dev/cu.usbmodem…` on macOS, `/dev/ttyACM*` on Linux |
| **Detected models** | UsbMonitor 3.5″ (rev A) and Turing 3.5″ (rev A) |

No vendor software or driver is needed. Close the vendor's app first — only one program can use the port at a time.

---

## Platform support

| Platform | Status | Notes |
|---|---|---|
| **Windows 10 / 11** | ✅ Tested with hardware | Standalone `TurmoScreen.exe` via `build.py` |
| **macOS 11+** | 🟡 Supported, not yet verified on hardware | Native window and menu-bar icon; `Turmo Screen.app` via `build.py` |
| **Linux** (X11 / Wayland) | ✅ Tested with hardware | Needs serial-port permission (see below) |

The GUI is Qt 6 (PySide6), so it uses each platform's native look, tray and notifications.
Fonts adapt automatically: Segoe UI on Windows, San Francisco on macOS, DejaVu / Noto on Linux.

---

## Installation

You need **Python 3.9 or newer**. The launch scripts create a local virtual environment and install the
dependencies ([`requirements.txt`](requirements.txt): PySide6, pyserial, Pillow, NumPy, psutil) on first run.

### Windows

```bat
git clone https://github.com/CyberDemon73/turmo-screen.git
cd turmo-screen
run.bat
```

### macOS

```bash
git clone https://github.com/CyberDemon73/turmo-screen.git
cd turmo-screen
chmod +x run.sh TurmoScreen.command
./run.sh            # or double-click TurmoScreen.command in Finder
```

### Linux

```bash
git clone https://github.com/CyberDemon73/turmo-screen.git
cd turmo-screen
chmod +x run.sh
./run.sh
```

Allow your user to open the screen (once):

```bash
sudo cp linux/70-turmo-screen.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
```

The rule also stops ModemManager from probing the device. If Qt reports a missing xcb plugin:
`sudo apt install libxcb-cursor0`.

### Manual setup

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
.venv/bin/python -m turmoscreen                  # add --hidden to start in the tray
```

### Build a standalone app

```bash
python build.py
```

| Platform | Output |
|---|---|
| Windows | `dist/TurmoScreen/TurmoScreen.exe` |
| macOS | `dist/Turmo Screen.app` (unsigned — open it the first time with right-click → Open) |
| Linux | `dist/TurmoScreen/TurmoScreen` |

Build on the platform you're targeting.

---

## Usage

1. Plug in the screen and start Turmo Screen — it finds the screen and connects automatically.
2. Pick a mode in the sidebar. The preview shows exactly what's on the screen.
3. Adjust the mode's options below the preview; changes appear on the screen immediately.
4. Use the top bar for brightness, orientation (landscape, portrait, or either flipped) and power.
5. Open **Screen** for picture tuning, the night schedule, frame-rate cap and start-at-login.

**Tips**

- Drag photos or GIFs onto the preview to show them instantly — animated files open in GIF mode, still images in Photo mode.
- In **Tasks**: press Enter to add, tick to complete, double-click to edit, drag to reorder.
- The **Claude Tokens** mode reads `~/.claude/projects/**/*.jsonl` (respects `CLAUDE_CONFIG_DIR`). Nothing leaves your computer.
- The **OpenCode** mode opens opencode's own database (`~/.local/share/opencode/`) read-only. Two things use the network: the public price list from models.dev for the estimated value (can be turned off), and the Go plan limits (off unless you turn them on).
- Settings live in `%APPDATA%\Turmo Screen` (Windows), `~/Library/Application Support/Turmo Screen` (macOS) or `~/.config/turmoscreen` (Linux).

---

## Performance

The panel takes one 64-byte USB packet every ~0.29 ms, about **220 KB/s**, whatever the packet holds. A full
480×320 picture is 300 KB, so repainting everything takes 1.4 s. Full-screen 60 fps would need 18 MB/s, fifteen times
what its USB connection can carry, so no software can do it.

What is possible is **60 updates per second**, each carrying the changes that matter most. The numbers below were
measured on a real screen on Linux in a virtual machine, where commands are slow; expect the same or better elsewhere.

| Mode | Updates per second | Frames that arrive complete |
|---|---|---|
| Claude Tokens, Arena, Focus, Timer, Message, Orbit | as needed, up to 60 | **59–60** per second |
| Little World | up to 60 | ~57 |
| Stopwatch (hundredths running) | 60 | ~54 |
| Code Rain | 60 | ~50 |
| Clock (sweeping hand, 30 steps per second) | 60 | ~35 |
| Token Reef (seven fish) | 60 | ~32–38 |

GIFs, with the size that *Smart* chose by itself:

| Clip | Size and frame rate | Part of the picture that lags, on average |
|---|---|---|
| Newton's cradle | 244×184 at 44 fps | 3 % |
| Rotating earth (11 fps file) | 120×120 at 22 fps, with in-between frames | 6 % |
| Rotating earth, *Big picture* | 260×260 at 11 fps | 13 % |
| Old film of a horse, grain everywhere | 172×112 at 10 fps | 32 % |

Clips with a still background look best; film grain and camera movement change every pixel and are the hardest case.

---

## How it works

```mermaid
flowchart LR
    subgraph GUI["GUI thread (Qt)"]
        W[Main window<br/>gallery · preview · settings]
    end
    subgraph Engine["Engine thread (60 Hz)"]
        M[Active mode<br/>render → 480×320 image]
        P[Picture adjustments<br/>warmth · contrast · …]
    end
    subgraph Link["Link thread (60 slots per second)"]
        D[Compare with the panel<br/>4×4 px tiles]
        R[Pick what looks most wrong<br/>and fits in 1/60 s]
        S[Send · wait for the receipt]
    end
    U[(Claude Code transcripts<br/>opencode database)] --> M
    W -- commands --> Engine
    M --> P -- newest frame --> D --> R --> S -- USB serial --> SCR[3.5″ screen]
    S -- receipt --> D
    P -- preview frame --> W
```

- **Rendering** — each mode returns a Pillow image at the orientation's logical size (480×320 or 320×480).
- **Engine** ([`engine.py`](turmoscreen/engine.py)) — renders the active mode on a steady clock, applies the picture
  settings, night schedule, banners and spotlight, and hands over the frame without ever waiting for the screen.
- **Driver** ([`device.py`](turmoscreen/device.py)) — always works from the newest frame. It knows what every tile on
  the panel shows, finds the cheapest rectangles that cover the changes, and fills each 1/60 s slot with the ones that
  look most wrong. Parts that had to wait gain priority, so everything arrives in the end.
- **Receipts** — the screen answers `HELLO` in order with everything else it is sent. A `HELLO` after each slot
  therefore tells when the slot has really been drawn, which keeps the delay at about two slots.
- **GIFs** ([`video.py`](turmoscreen/video.py)) — removes dithering flicker, measures how much changes between frames,
  and computes in-between frames with optical flow where the link has room for them.
- **Transitions** — a new full picture needs over a second, so the order in which it arrives becomes the effect.

> **Protocol note.** The firmware tells commands from pixels by the length of the USB packet: exactly 6 bytes is a
> command, anything else is pixel data. A command must therefore always be a separate write, and padding it to a full
> packet turns it into pixels.

---

## Project structure

```
turmo-screen/
├── turmoscreen/              # the application package (python -m turmoscreen)
│   ├── __main__.py           # entry point
│   ├── gui.py                # main window, sidebar, commands, tray icon
│   ├── widgets.py, theme.py  # preview, gallery, link graph, command palette; the dark look
│   ├── screen_panel.py       # Screen page (picture, updates, AI agents, night, device, app)
│   ├── engine.py             # render loop thread, picture adjustments, banners, spotlight
│   ├── device.py             # serial driver: tile comparison, 60 Hz link thread, transitions
│   ├── video.py              # GIF engine: flicker removal, in-between frames, automatic size
│   ├── usage.py              # Claude Code usage reader
│   ├── opencode.py           # opencode usage reader, model prices
│   ├── autostart.py          # start at login (Windows / macOS / Linux)
│   ├── settings.py           # JSON settings in the platform config folder
│   ├── draw.py, fonts.py     # drawing helpers, app icon, cross-platform fonts
│   └── modes/                # one file per display mode
├── tests/                    # run.py = all tests; bench.py = frame rates, emulated or on the real screen
├── docs/
│   ├── images/               # README images
│   └── make_screenshots.py   # regenerates the images from demo data
├── linux/70-turmo-screen.rules  # udev rule for serial access
├── legacy/windows-powershell # the original PowerShell/C# prototypes
├── build.py                  # PyInstaller build (.exe / .app)
├── run.bat · run.sh · TurmoScreen.command
└── requirements.txt
```

---

## Adding your own mode

A mode is a small class: `render()` returns an image, `build_settings()` returns its Qt panel.

```python
# turmoscreen/modes/hello.py
from PIL import Image, ImageDraw
from ..fonts import font
from .base import Mode, panel


class HelloMode(Mode):
    id = "hello"
    name = "Hello"
    description = "A minimal example mode."
    DEFAULTS = {"name": "world"}

    def fps(self):
        return 1.0                      # how often to redraw

    def render(self, now):
        w, h = self.size                # 480×320 or 320×480
        img = Image.new("RGB", (w, h), (20, 20, 24))
        ImageDraw.Draw(img).text((w / 2, h / 2), f"Hello, {self.cfg['name']}!",
                                 font=font(36, "bold"), fill="white", anchor="mm")
        return img

    def build_settings(self):
        widget, form = panel(self)
        return widget
```

Register it in [`turmoscreen/modes/__init__.py`](turmoscreen/modes/__init__.py) by adding `HelloMode` to `MODE_CLASSES`.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| **"COMx is busy or not permitted"** | Another program holds the port — close the vendor's app (or a second Turmo Screen). On Linux install the udev rule. |
| **Screen not found** | Re-plug it and press ⟳ next to the port list. Check it appears as `1a86:5722`. |
| **Garbled picture** | Use **Screen → Reboot screen**, or unplug and re-plug. Setting *Full refresh every* to a few minutes also clears leftovers. |
| **Animation is slow** | Expected for full-screen motion — see [Performance](#performance). Use GIF size *Smart*. |
| **Taskbar shows the Python icon** | Unpin and re-pin the app; Windows caches icons. |
| **No opencode data** | opencode must have run on this computer; the database it found is shown in the OpenCode panel. |
| **No token data** | Claude Code must have run on this computer; check the folder shown in the Claude Tokens panel. |

---

## License

Released under the [MIT License](LICENSE).

---

## Acknowledgements

- The revision A serial protocol is the one used by the open-source
  [turing-smart-screen-python](https://github.com/mathoudebine/turing-smart-screen-python) project, which
  documents these screens in depth.
- Built with [PySide6](https://doc.qt.io/qtforpython-6/), [Pillow](https://python-pillow.org/),
  [pyserial](https://github.com/pyserial/pyserial), [NumPy](https://numpy.org/) and [psutil](https://github.com/giampaolo/psutil).

*Turmo Screen is an independent project. It is not affiliated with or endorsed by Anthropic, Apple or the screen's
manufacturers. "Claude" and "Claude Code" are trademarks of Anthropic.*
