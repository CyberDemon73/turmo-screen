<div align="center">

<img src="docs/images/logo.png" alt="Turmo Screen logo" width="128" height="128">

# Turmo Screen

**A desktop app that turns a cheap 3.5″ USB screen into a live display for your AI agents, tasks, work and more.**

![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows&logoColor=white)
![macOS](https://img.shields.io/badge/macOS-supported-000000?logo=apple&logoColor=white)
![Linux](https://img.shields.io/badge/Linux-supported-FCC624?logo=linux&logoColor=black)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Qt](https://img.shields.io/badge/GUI-PySide6%20%2F%20Qt%206-41CD52?logo=qt&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-blue)

<img src="docs/images/hero.png" alt="Turmo Screen showing the AI Arena and Little World modes" width="100%">

</div>

## What it does

- **Follows your AI agents.** Live token counts for Claude Code and opencode, and a full-screen alert when one of them waits for you.
- **Runs your tasks.** Write a task in plain words. It stands on a launch pad and takes off when you finish it.
- **Shows your work.** Long-running commands, git projects, network, connected phones, or the output of any command.
- **Listens to your scripts.** `turmo --progress 60 "dumping"` puts a progress bar on the screen from any terminal.
- **Looks good when idle.** Clocks, GIFs, photos and living scenes, updated up to 60 times a second.

There are 24 screens ("modes"), each with a landscape and a portrait layout.

## Contents

**Use it:** [Quick start](#quick-start) · [Modes](#modes) · [Tasks](#tasks) · [Agent alerts](#agent-alerts) · [The turmo command](#the-turmo-command) · [The app](#the-app) · [Privacy](#privacy) · [Troubleshooting](#troubleshooting)

**Know more:** [Supported screens](#supported-screens) · [Platforms](#platforms) · [Build a standalone app](#build-a-standalone-app) · [Performance](#performance) · [How it works](#how-it-works) · [Development](#development) · [What's new](#whats-new)

---

## Quick start

You need a [supported screen](#supported-screens). Nothing else has to be installed.

**1. Download one file** from the [latest release](https://github.com/CyberDemon73/turmo-screen/releases/latest) and open it:

| System | File | What to do |
|---|---|---|
| Windows 10, 11 | `…-windows-setup.exe` | Double-click it. It needs no administrator rights |
| Mac with Apple Silicon (M1 or newer), macOS 14+ | `…-mac-apple-silicon.dmg` | Drag the app into Applications |
| Mac with Intel, macOS 14+ | `…-mac-intel.dmg` | Drag the app into Applications |
| Ubuntu 22.04+, Debian 12+, Mint, Kali (64-bit) | `…-linux-debian-ubuntu.deb` | Double-click it, or run `sudo apt install ./TurmoScreen-*.deb` |
| Other Linux, such as Fedora 36+ or Arch (64-bit) | `…-linux-other.tar.gz` | Unpack it and start `TurmoScreen`. See the permission below |

**2. Allow it to run**

- **Windows** may say "Windows protected your PC", because the app is not signed. Choose *More info → Run anyway*.
- **macOS** blocks the first start, because the app is not notarized by Apple. Open *System Settings → Privacy & Security*,
  scroll down and choose *Open Anyway*.
- **Other Linux** needs permission to use the screen, once; the `.deb` does this by itself. In the unpacked folder:

  ```bash
  sudo cp 70-turmo-screen.rules /etc/udev/rules.d/
  sudo udevadm control --reload && sudo udevadm trigger
  ```

**3. Start it and plug in the screen.** The app finds the screen and connects by itself. Then pick a mode in the sidebar: the
preview shows exactly what is on the screen, and the options below it apply at once.

Close the screen vendor's own app first: only one program can use the screen at a time.

### Run it from the source code

This needs **Python 3.10 or newer**.

```bash
git clone https://github.com/CyberDemon73/turmo-screen.git
cd turmo-screen
```

Then start it with `run.bat` on Windows or `sh run.sh` on macOS and Linux. The first start creates a local Python environment
and installs what the app needs. On Linux, the file for the permission above is in the `linux` folder.

---

## Modes

<p align="center">
  <img src="docs/images/modes-landscape.png" alt="Eighteen of the modes in landscape" width="100%">
</p>

### AI

| Mode | What it shows |
|---|---|
| **Claude Tokens** | Today's tokens by type, burn rate, the last 7 days, and your plan's 5-hour and weekly limits |
| **OpenCode** | The same for opencode, plus models, speed, tools, errors and what it would cost at public API prices |
| **AI Arena** | Claude and opencode in a tug-of-war over who used more tokens |

### Work

| Mode | What it shows |
|---|---|
| **Tasks** | Your to-dos as a launch pad, star map, board or list. See [Tasks](#tasks) |
| **Long Runs** | Commands running in your terminals, how long and how busy, with a banner when a long one ends |
| **Repos** | Your git projects: uncommitted changes, unpushed commits, and the last two weeks |
| **Network** | Your IP addresses (VPN first), live traffic, and which programs listen on which ports |
| **Devices** | Phones on your USB cables: battery, model, iOS or Android version, and a banner when one drops off |
| **Watch** | Any command of yours, repeated every few seconds, with changed lines lit up. A single number gets a graph |

### Time

| Mode | What it shows |
|---|---|
| **Clock** | An analog or large digital clock, dark or light |
| **Calendar** | This month, with countdowns to your own dates |
| **Focus** | A Pomodoro timer that counts today's sessions |
| **Timer** | A countdown that flashes and notifies you at the end |
| **Stopwatch** | A stopwatch with laps |
| **Progress** | How much of the day, week, month and year is gone |

### Ambient

| Mode | What it shows |
|---|---|
| **Little World** | A landscape with your real time of day and moon. It storms when the processor is busy, and today's tokens grow the forest |
| **Token Reef** | An aquarium where every AI model you used today is a fish |
| **Orbit** | A small solar system |
| **Code Rain** | Falling code with your own words hidden in it |
| **Life** | Conway's Game of Life |

### Media and tools

| Mode | What it shows |
|---|---|
| **GIF** | Animated GIF, WebP and PNG files, cleaned up and sized to play smoothly |
| **Photo** | One photo or a slideshow |
| **System** | Processor, memory, network and disk use |
| **Message** | Your own text, such as "In a meeting" |

### Portrait

Every mode also has a layout made for portrait:

<p align="center">
  <img src="docs/images/modes-portrait.png" alt="Modes in portrait orientation" width="100%">
</p>

---

## Tasks

<p align="center">
  <img src="docs/images/tasks-views.png" alt="Tasks: launch pad, a launch, star map and board" width="100%">
</p>

Type a task the way you would say it, on the Tasks page or anywhere in the app with **Ctrl+K** and a leading `+`:

| You type | You get |
|---|---|
| `Send report tomorrow 5pm` | A task due tomorrow at 17:00, with a reminder on the screen |
| `Pay rent every month !!` | A monthly task with medium priority (`!` is low, `!!!` is high) |
| `Write docs #work ~45m` | The tag *work* and a 45-minute plan for the task timer |
| `Release > test > build > publish` | A task with three steps |

Dates can be `today`, `tonight`, `friday`, `next monday`, `in 3 days`, `in 20 min`, `24 dec` or `2027-01-31`.

Every finished task lights a star in the constellation of the day and earns points.

---

## Agent alerts

<p align="center">
  <img src="docs/images/needs-you.png" alt="Claude needs you, opencode needs you, and a progress bar" width="100%">
</p>

When Claude Code or opencode asks for permission or has a question, the whole screen tells you. After 90 seconds it shrinks to
a small mark in the corner, and it goes away once you have answered.

**To switch it on:** open **Screen → Connections** and press **Set up…** next to Claude Code or opencode. The app first shows
what it will change. You can remove it in the same place.

| For | What is added |
|---|---|
| Claude Code | Three hooks in Claude Code's `settings.json`; a copy of the old file is kept next to it |
| opencode 2 | One plugin file in opencode's `plugins` folder |

They pass on which kind of tool is asking and the name of the folder, never the command or the text. They can't approve,
block or change anything.

To see what it looks like, press **Ctrl+K** and choose *Test the "needs you" screen*.

---

## The turmo command

`turmo` lets any script or terminal use the screen while the app is running. Switch it on under **Screen → Connections**.
It needs Python 3 on your computer, and so does the alert for Claude Code.

| Command | What happens |
|---|---|
| `turmo "scan finished" --text "12 hosts" --color green` | Shows a banner |
| `turmo --progress 60 "dumping"` | Shows a progress bar; `100` ends it, `--fail` ends it in red |
| `turmo --run make -j8` | Runs the command as usual, then shows whether it worked |
| `turmo --task "call mom tomorrow 5pm"` | Adds a task |
| `turmo --mode clock` | Switches the screen to a mode |

For example, in a script:

```bash
for i in $(seq 1 10); do
    ./step.sh "$i"
    turmo --progress $((i * 10)) "processing"
done
```

If the app is closed, `turmo` prints a short note and returns 1. Commands started with `--run` run either way and keep their
own exit code.

---

## The app

<p align="center">
  <img src="docs/images/app-tasks.png" alt="Turmo Screen app window with the Tasks page" width="100%">
</p>

| Shortcut | What it does |
|---|---|
| **Ctrl+K** | Finds any mode or action; start with `+` to add a task |
| **Ctrl+G** | Opens the gallery, with a live picture of every mode |
| **Ctrl+F** | Searches the modes |
| **Ctrl+←** / **Ctrl+→** | Steps through the modes |

On a Mac, press **⌘** instead of **Ctrl**.

You can also drag a photo or GIF onto the preview to show it. Closing the window keeps the app running in the system tray (the
menu bar on macOS); quit from the tray icon.

<details>
<summary><b>More pictures of the app</b></summary>

<p align="center">
  <img src="docs/images/app-main.png" alt="App window with the AI Arena mode" width="100%">
  <img src="docs/images/app-gallery.png" alt="App window with the gallery" width="100%">
  <img src="docs/images/app-screen-settings.png" alt="App window with the Screen page" width="100%">
</p>

</details>

The top bar has brightness, orientation and power. Everything else about the display is on the **Screen** page:

| Section | What you can set |
|---|---|
| **Picture** | Warmth, contrast, saturation, black and white, inverted colors, mirror image |
| **Updates** | Frame-rate limit, the effect between modes, periodic full refresh, freeze |
| **Auto-rotate** | Switch between the modes you tick every few seconds |
| **AI agents** | Banner when an agent finishes, full-screen alert when one waits, and switching to the one at work |
| **Connections** | Claude Code, opencode and the `turmo` command |
| **Night schedule** | Dim the screen or turn it off between two times |
| **Device** | Model, port, data rate, and rebooting the screen |
| **App** | Start at login, keep running in the tray, connect on start |

---

## Privacy

The app reads its data from your own computer and has no account or tracking of its own. It never shows or stores your
conversations with Claude or opencode.

It uses the internet for three things, each with its own switch:

| What | Where it connects | At first |
|---|---|---|
| Claude plan limits | Anthropic, with your Claude Code login | On |
| Model prices, for opencode's estimated cost | models.dev | On |
| OpenCode Go plan limits | opencode.ai, with your opencode login | Off |

Commands that you run in **Watch** can of course use the network themselves.

Other things worth knowing:

- **Long Runs** shows the names of programs and scripts, never the full command line, because that can hold passwords.
- **Repos** only reads. It doesn't fetch, and it skips projects whose own git settings could start other programs.
- **Devices** never makes a phone show a prompt. An iPhone shows its details only if it already trusts this computer.
- **`turmo` and the agent alerts** use small files in a private folder of the app, not a network port.

| System | Where settings and tasks are kept |
|---|---|
| Windows | `%APPDATA%\Turmo Screen` |
| macOS | `~/Library/Application Support/Turmo Screen` |
| Linux | `~/.config/turmoscreen` |

---

## Troubleshooting

| Problem | What to do |
|---|---|
| **The port is busy or not permitted** | Close the vendor's app or a second Turmo Screen. On Linux, see step 2 of the [quick start](#quick-start). |
| **Screen not found** | Plug it in again and press ⟳ next to the port list. It should appear as USB device `1a86:5722`. |
| **Garbled picture** | Use **Screen → Reboot screen**, or plug it in again. |
| **Animation is slow** | Full-screen motion is limited by the hardware, see [Performance](#performance). For GIFs, use the size *Smart*. |
| **No Claude or opencode data** | The agent must have run on this computer. The mode's page shows the folder or database it looks in. |
| **No agent alert** | Check that **Screen → Connections** says it is on, then restart the agent. |
| **`turmo`: command not found** | On macOS and Linux, add `~/.local/bin` to your `PATH`. |
| **An Android phone shows no details** | Turn on USB debugging and start adb once with `adb devices`. |
| **Linux: missing xcb plugin** | `sudo apt install libxcb-cursor0` |
| **Windows: taskbar shows the Python icon** | Unpin the app and pin it again. |

---

## Supported screens

3.5″ **"Turing" / "UsbMonitor"** screens that use the *revision A* protocol. They are sold under many names, such as "PC case
monitor", "AIDA64 sub-screen" or "Turing Smart Screen 3.5″".

| | |
|---|---|
| **USB ID** | `1a86:5722` (serial number `USB35INCHIPSV2`) |
| **Panel** | 3.5″ IPS, 480×320 pixels, 65,536 colors |
| **Connection** | USB serial: `COMx` on Windows, `/dev/cu.usbmodem…` on macOS, `/dev/ttyACM*` on Linux |

No vendor software or driver is needed.

## Platforms

| System | Automated tests | Tested with a real screen |
|---|---|---|
| **Linux** (X11, Wayland) | Yes | Yes, version 2.2 |
| **Windows 10, 11** | Yes | Yes, version 1. Version 2 not yet |
| **macOS 14 or newer** | Yes, on macOS 15 and 26 | Not yet |

The automated tests run for every release. They also install the finished download, draw every mode with it and remove it again.

**Devices** works best on Linux. Elsewhere it needs `adb` for Android phones or the libimobiledevice tools for iPhones, and it
doesn't show recovery, DFU or fastboot modes.

## Build a standalone app

GitHub builds all downloads by itself when a version tag such as `v2.2.1` is pushed
([`release.yml`](.github/workflows/release.yml)), and prepares a draft release with them.

To build it yourself, start the app from the source code once, then run this on the system you want it for:

```bash
.venv/bin/python build.py            # Windows: .venv\Scripts\python build.py
.venv/bin/python pack.py             # makes the file to share: setup file, disk image or package
```

| System | Result |
|---|---|
| Windows | `dist/TurmoScreen/TurmoScreen.exe` |
| macOS | `dist/Turmo Screen.app` (not notarized, see the [quick start](#quick-start)) |
| Linux | `dist/TurmoScreen/TurmoScreen` |

---

## Performance

**In short:** small moving parts run at up to 60 frames per second. Repainting the whole screen takes 1.4 seconds, and no
software can change that: the USB connection carries about 220 KB per second, and a full picture is 300 KB.

The app therefore sends 60 small updates per second, with the most visible changes first.

| Mode | Complete frames per second |
|---|---|
| Claude Tokens, Arena, Focus, Timer, Message, Orbit, Tasks | **59–60** |
| Little World, Network, opencode alert | 57 |
| Claude alert | 54 |
| Stopwatch | 54 |
| Code Rain | 50 |
| Clock with a sweeping hand | 35 |
| Token Reef with seven fish | 32–38 |
| Devices | 30, on purpose |
| Tasks, during a launch | 22 |

<details>
<summary><b>GIFs</b></summary>

GIFs at the size that *Smart* chose by itself, unless noted:

| Clip | Size and frame rate | Part of the picture that lags, on average |
|---|---|---|
| Newton's cradle | 244×184 at 44 fps | 3 % |
| Rotating earth (11 fps file) | 120×120 at 22 fps, with in-between frames | 6 % |
| Rotating earth, *Big picture* | 260×260 at 11 fps | 13 % |
| Old film of a horse, grain everywhere | 172×112 at 10 fps | 32 % |

A still background plays best. Film grain and camera movement change every pixel and are the hardest case.

</details>

All numbers come from a real screen on Linux in a virtual machine.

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

## Development

```bash
.venv/bin/python tests/run.py                  # all tests, no screen needed
.venv/bin/python tests/packaged.py             # tries the app that build.py made
.venv/bin/python tests/bench.py tasks          # frame rate on a simulated screen
.venv/bin/python tests/bench.py tasks --port auto    # the same on the real one
.venv/bin/python docs/make_screenshots.py      # makes the pictures in this file from demo data
```

<details>
<summary><b>Project structure</b></summary>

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
│   ├── taskbook.py           # tasks: plain-language entry, repeats, timer, points (no drawing, no Qt)
│   ├── task_manager.py       # Tasks page of the window
│   ├── cli.py                # the turmo command (runs on its own, standard library only)
│   ├── inbox.py              # messages from other programs, waiting agents, progress bars
│   ├── integrations.py       # sets up and removes the hooks and the command
│   ├── background.py         # repeating background checks, running programs safely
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
├── build.py                  # makes the app with PyInstaller
├── pack.py                   # makes the setup file, disk image or Linux package from it
├── windows/setup.iss         # the setup file for Windows
├── run.bat · run.sh · TurmoScreen.command
└── requirements.txt
```

</details>

<details>
<summary><b>Add your own mode</b></summary>

A mode is a small class: `render()` returns a picture, `build_settings()` returns its settings panel.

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

Add `HelloMode` to `MODE_CLASSES` in [`turmoscreen/modes/__init__.py`](turmoscreen/modes/__init__.py).

</details>

---

## What's new

**2.2**
- Full-screen alert when Claude Code or opencode waits for you
- The `turmo` command for scripts and terminals
- New mode: Devices
- Installers for Windows and macOS, a package for Linux, and a new icon

**2.1**
- Tasks rebuilt as Mission Control, with plain-language entry, reminders, repeats, steps and a timer
- New modes for work: Long Runs, Repos, Network and Watch

**2.0**
- New driver with 60 updates per second, and smoother GIFs
- New modes: OpenCode, AI Arena, Little World, Token Reef and Code Rain
- New window with a gallery and a command palette

---

## License

Released under the [MIT License](LICENSE).

## Acknowledgements

- The revision A serial protocol is the one used by the open-source
  [turing-smart-screen-python](https://github.com/mathoudebine/turing-smart-screen-python) project, which
  documents these screens in depth.
- Built with [PySide6](https://doc.qt.io/qtforpython-6/), [Pillow](https://python-pillow.org/),
  [pyserial](https://github.com/pyserial/pyserial), [NumPy](https://numpy.org/) and [psutil](https://github.com/giampaolo/psutil).

*Turmo Screen is an independent project. It is not affiliated with or endorsed by Anthropic, Apple or the screen's
manufacturers. "Claude" and "Claude Code" are trademarks of Anthropic.*
