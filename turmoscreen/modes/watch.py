"""Watch: any command of yours, run again every few seconds, with what changed lit up. A single number becomes a graph."""
import re
import sys
import time
from collections import deque

from PIL import Image, ImageDraw

from ..background import Poller, clean_env, kill_tree, run
from ..draw import BG, MUTED, PANEL, TEXT, blend, ellipsize
from ..fonts import font
from .base import Mode, panel

ACCENT, RED, GREEN = (104, 176, 248), (248, 88, 72), (96, 208, 128)
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]")
NUMBER = re.compile(r"\s*([-+]?\d[\d,_]*(?:\.\d+)?)\s*([^\s\d]{0,6})\s*")
TIMEOUT = 30
if sys.platform == "win32":
    EXAMPLES = {"Processes": "tasklist /fo table /nh", "Connections": "netstat -ano"}
else:
    EXAMPLES = {"Disk space": "df -h", "Busiest programs": "ps -Ao pcpu,pmem,comm -r | head -12" if sys.platform == "darwin"
                else "ps -eo pcpu,pmem,comm --sort=-pcpu | head -12", "Who is logged in": "w",
                "Containers": "docker ps --format '{{.Names}}  {{.Status}}'", "Files in Downloads (a number)": "ls ~/Downloads | wc -l"}


def tidy(text):
    """Printable lines of a program's output: no colour codes, tabs opened, redrawn lines as they ended up."""
    out = []
    for line in ANSI.sub("", text).split("\n"):
        line = line.rstrip("\r").split("\r")[-1].expandtabs(8).rstrip()
        out.append("".join(c if c.isprintable() else " " for c in line))
    while out and not out[-1]:
        out.pop()
    return out


class WatchMode(Mode):
    id = "watch"
    name = "Watch"
    group = "Work"
    description = ("Runs a command of yours every few seconds while this mode is on the screen, and lights up the lines "
                   "that changed. If it prints one number, you get a big number with a graph.")
    DEFAULTS = {"command": "", "title": "", "every": 5}

    def __init__(self, settings):
        super().__init__(settings)
        self.poller = Poller(self._run, lambda: max(1, int(self.cfg["every"])))
        self._process = None
        self._key = self._img = None
        self._reset()

    def _reset(self):
        self.lines, self.changed, self.status, self.at, self.version = [], set(), None, 0.0, 0
        self.number, self.unit, self.hist, self._for = None, "", deque(maxlen=120), self.cfg["command"]

    def fps(self):
        return 10.0

    def activate(self):
        self.poller.start()

    def deactivate(self):
        self.poller.stop()
        p = self._process
        if p is not None and p.poll() is None:
            kill_tree(p)

    shutdown = deactivate

    def _run(self):
        command = self.cfg["command"].strip()
        if command != self._for:
            self._reset()
            self._for = command
        if not command:
            return

        def started(p):
            self._process = p
            if not self.poller.running:  # left the screen in the meantime
                kill_tree(p)
        try:
            code, text, note = run(command, TIMEOUT, shell=True, env=clean_env(COLUMNS="80", TERM="dumb"), started=started)
        except OSError as e:
            code, text, note = 1, str(e), None
        finally:
            self._process = None
        if command != self.cfg["command"].strip() or not self.poller.running:
            return
        lines = tidy(text)
        m = NUMBER.fullmatch(lines[0]) if len(lines) == 1 else None
        self.number = float(re.sub("[,_]", "", m.group(1))) if m else None
        self.unit = m.group(2) if m else ""
        if m:
            self.hist.append(self.number)
        before = self.lines
        self.changed = {i for i, line in enumerate(lines) if i >= len(before) or line != before[i]} if self.at else set()
        self.lines = lines
        self.status = "stopped after 30 s" if note == "timeout" else f"exit code {code}" if code and not note else None
        self.at = time.time()
        self.version += 1

    def render(self, now):
        key = (self.version, self.at, self.size, self.cfg["command"], self.cfg["title"])
        if key != self._key:
            self._img, self._key = self._draw(), key
        if not self.at or not self.cfg["command"].strip():
            return self._img
        img = self._img.copy()  # a thin line runs until the next look
        w, h = self.size
        share = max(0.0, min(1.0, (now - self.at) / max(1, int(self.cfg["every"]))))
        ImageDraw.Draw(img).rectangle((0, h - 3, int(w * share), h - 1), fill=ACCENT)
        return img

    def _draw(self):
        w, h = self.size
        img = Image.new("RGB", (w, h), BG)
        d = ImageDraw.Draw(img)
        command = self.cfg["command"].strip()
        if not command:
            d.text((w / 2, h / 2 - 8), "Watch a command", font=font(26, "semibold"), fill=TEXT, anchor="ms")
            d.text((w / 2, h / 2 + 20), "Type one in the app, e.g.  df -h", font=font(15), fill=MUTED, anchor="ms")
            return img
        d.rectangle((0, 0, w, 34), fill=PANEL)
        color = MUTED if not self.at else RED if self.status else GREEN
        d.ellipse((12, 13, 21, 22), fill=color)
        right = self.status or f"every {max(1, int(self.cfg['every']))} s"
        d.text((w - 12, 23), right, font=font(13), fill=RED if self.status else MUTED, anchor="rs")
        d.text((30, 23), ellipsize(self.cfg["title"].strip() or command, font(16, "semibold"), w - 54 - font(13).getlength(right)),
               font=font(16, "semibold"), fill=TEXT, anchor="ls")
        if not self.at:
            d.text((w / 2, h / 2 + 10), "running…", font=font(18), fill=MUTED, anchor="ms")
            return img
        if self.number is not None:
            self._draw_number(d)
            return img
        if not self.lines:
            d.text((w / 2, h / 2 + 10), "no output", font=font(18), fill=MUTED, anchor="ms")
            return img
        # the largest letters that still show everything, down to a readable size
        longest = max(len(line) for line in self.lines)
        for size in range(18, 10, -1):
            f, step = font(size, "mono"), round(size * 1.28)
            rows = (h - 44) // step
            if f.getlength("0") * longest <= w - 20 and rows >= len(self.lines):
                break
        columns = int((w - 20) / f.getlength("0"))
        over = len(self.lines) - rows
        for i, line in enumerate(self.lines[:rows if over <= 0 else rows - 1]):
            y = 40 + i * step
            if i in self.changed:
                d.rectangle((4, y, w - 4, y + step - 1), fill=blend(BG, ACCENT, 0.28))
            cut = line if len(line) <= columns else line[:columns - 1] + "…"
            d.text((10, y + round(size * 1.0)), cut, font=f, fill=TEXT, anchor="ls")
        if over > 0:
            d.text((10, 40 + (rows - 1) * step + size), f"… {over + 1} more lines", font=f, fill=MUTED, anchor="ls")
        return img

    def _draw_number(self, d):
        w, h = self.size
        text = self.lines[0].strip()
        size = 96
        while size > 30 and font(size, "bold").getlength(text) > w - 40:
            size -= 6
        d.text((w / 2, 150), text, font=font(size, "bold"), fill=TEXT, anchor="ms")
        hist = list(self.hist)
        if len(hist) > 1:
            change = hist[-1] - hist[0]
            d.text((w / 2, 178), f"{change:+g} since {fmt_ago(len(hist) - 1, self.cfg['every'])}" if change else "steady",
                   font=font(14), fill=MUTED, anchor="ms")
            lo, hi = min(hist), max(hist)
            y0, y1 = 200, h - 22
            pts = [(16 + (w - 32) * i / (len(hist) - 1), y1 - (y1 - y0) * ((v - lo) / (hi - lo) if hi > lo else 0.5))
                   for i, v in enumerate(hist)]
            d.polygon([*pts, (w - 16, y1), (16, y1)], fill=blend(BG, ACCENT, 0.2))
            d.line(pts, fill=ACCENT, width=3)

    def build_settings(self):
        from PySide6.QtWidgets import QComboBox, QLineEdit, QSpinBox
        w, form = panel(self)
        command = QLineEdit(self.cfg["command"])
        command.setPlaceholderText("any command, e.g.  df -h")

        def store():  # only when typing is finished: half a command must never run
            if command.text().strip() != self.cfg["command"]:
                self.set("command", command.text().strip())
                self.poller.poke()
        command.editingFinished.connect(store)
        form.addRow("Command:", command)
        examples = QComboBox()
        examples.addItem("Pick an example…", None)
        for name, line in EXAMPLES.items():
            examples.addItem(name, line)

        def pick():
            if examples.currentData():
                command.setText(examples.currentData())
                store()
        examples.activated.connect(pick)
        form.addRow("", examples)
        title = QLineEdit(self.cfg["title"])
        title.setPlaceholderText("shown instead of the command")
        title.textChanged.connect(lambda v: self.set("title", v))
        form.addRow("Title:", title)
        every = QSpinBox()
        every.setRange(1, 3600)
        every.setSuffix(" s")
        every.setValue(int(self.cfg["every"]))
        every.valueChanged.connect(lambda v: self.set("every", v))
        form.addRow("Run every:", every)
        return w


def fmt_ago(rounds, every):
    s = rounds * max(1, int(every))
    return f"{s} s ago" if s < 120 else f"{s // 60} min ago"
