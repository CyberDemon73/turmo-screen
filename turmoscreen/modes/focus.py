"""Focus mode: Pomodoro work/break cycles with a count of the sessions finished today."""
import math
import threading
import time
from datetime import date, datetime, timedelta

from PIL import Image, ImageDraw
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox

from ..draw import draw_mono, ellipsize, fmt_clock
from ..fonts import font
from .base import Mode, panel
from .timer import BG, FG, MUTED, Notifier, progress_ring

TOMATO = (248, 88, 64)
PHASES = {  # label on the screen, colour, settings key holding its minutes, short name
    "work": ("FOCUS", TOMATO, "work", "Focus"),
    "short": ("SHORT BREAK", (48, 208, 88), "short", "Break"),
    "long": ("LONG BREAK", (104, 160, 248), "long", "Long break"),
}
FLASH_BG = (48, 48, 48)
FLASH_SECONDS = 6
HISTORY_DAYS = 60


class FocusMode(Mode):
    id = "focus"
    name = "Focus"
    group = "Time"
    description = ("Pomodoro timer: focus sessions with short breaks, and a long break after a few rounds. "
                   "Counts the sessions you finish each day.")
    DEFAULTS = {"work": 25, "short": 5, "long": 15, "rounds": 4, "auto": True, "beep": True, "task": "",
                "history": {}}

    def __init__(self, settings):
        super().__init__(settings)
        self.phase = "work"
        self.running = False
        self.end = 0.0
        self.left = self._length("work")
        self.done_in_cycle = 0
        self.changed_at = None
        self.notifier = Notifier()
        self._lock = threading.Lock()  # state is touched by the GUI and by the engine thread

    # ------------------------------------------------------------ state
    def _length(self, phase):
        return max(1, int(self.cfg[PHASES[phase][2]])) * 60.0

    def _rounds(self):
        return max(2, min(8, int(self.cfg["rounds"])))

    def remaining(self):
        return max(0.0, self.end - time.monotonic()) if self.running else self.left

    def today_count(self):
        try:
            return int(self.cfg["history"].get(date.today().isoformat(), 0))
        except (TypeError, ValueError):
            return 0

    def next_phase(self, completed=True):
        if self.phase != "work":
            return "work"
        done = self.done_in_cycle + (1 if completed else 0)
        return "long" if completed and done % self._rounds() == 0 else "short"

    def _advance(self, completed):
        nxt = self.next_phase(completed)
        if self.phase == "work" and completed:
            self.done_in_cycle += 1
            history = {k: v for k, v in self.cfg["history"].items()
                       if k >= (date.today() - timedelta(days=HISTORY_DAYS)).isoformat()}
            history[date.today().isoformat()] = self.today_count() + 1
            self.set("history", history)
        self.phase = nxt
        self.left = self._length(nxt)

    def start(self):
        with self._lock:
            if not self.running:
                self.end = time.monotonic() + self.left
                self.running = True

    def pause(self):
        with self._lock:
            if self.running:
                self.left = self.remaining()
                self.running = False

    def skip(self):
        """Jump to the next phase; a skipped focus session is not counted."""
        with self._lock:
            self._advance(False)
            if self.running:
                self.end = time.monotonic() + self.left

    def reset(self):
        with self._lock:
            self.running = False
            self.phase = "work"
            self.done_in_cycle = 0
            self.left = self._length("work")

    def lengths_changed(self):
        with self._lock:
            if not self.running:
                self.left = self._length(self.phase)

    def _tick(self):
        with self._lock:
            now = time.monotonic()
            if not (self.running and now >= self.end):
                return
            was = self.phase
            self._advance(True)
            self.changed_at = now
            if self.cfg["auto"]:
                self.end = now + self.left
            else:
                self.running = False
        self.notifier.finished.emit("Focus session done. Time for a break." if was == "work"
                                    else "Break over. Back to focus.")

    # ------------------------------------------------------------ render
    def fps(self):
        return 60.0 if self.running else 2.0

    def _column(self, d, x, y, title, big, small):
        d.text((x, y), title, font=font(13, "semibold"), fill=MUTED, anchor="ms")
        d.text((x, y + 36), big, font=font(30 if len(big) < 4 else 19, "bold"), fill=FG, anchor="ms")
        d.text((x, y + 56), small, font=font(13), fill=MUTED, anchor="ms")

    def render(self, now):
        self._tick()
        w, h = self.size
        left, total = self.remaining(), self._length(self.phase)
        label, color, _, _ = PHASES[self.phase]
        mono = time.monotonic()
        flash = self.changed_at is not None and mono - self.changed_at < FLASH_SECONDS
        bg = FLASH_BG if flash and int((mono - self.changed_at) * 2) % 2 == 0 else BG
        img = Image.new("RGB", (w, h), bg)
        cx, cy = w // 2, (184 if self.portrait else h // 2)
        ring = progress_ring(min(1.0, left / total), color if self.running else MUTED, bg)
        img.paste(ring, (cx - ring.width // 2, cy - ring.height // 2))
        d = ImageDraw.Draw(img)

        d.text((cx, cy - 44), label, font=font(16, "semibold"), fill=color, anchor="ms")
        txt = fmt_clock(math.ceil(left))
        draw_mono(d, (cx, cy + 26), txt, font(64 if len(txt) <= 5 else 50, "bold"), FG, anchor="ms")
        task = self.cfg["task"].strip()
        if task:
            sub = ellipsize(task, font(16), 190)
        elif self.running:
            sub = "until " + datetime.fromtimestamp(now + left).strftime("%H:%M")
        else:
            sub = "paused" if left < total else "ready"
        d.text((cx, cy + 56), sub, font=font(16), fill=MUTED, anchor="ms")

        rounds = self._rounds()
        filled = rounds if self.phase == "long" else self.done_in_cycle % rounds
        x0 = cx - (rounds - 1) * 9
        for i in range(rounds):
            x, y = x0 + i * 18, cy + 82
            if i < filled:
                d.ellipse((x - 5, y - 5, x + 5, y + 5), fill=TOMATO)
            else:
                d.ellipse((x - 5, y - 5, x + 5, y + 5), outline=MUTED, width=2)

        n = self.today_count()
        nxt = self.next_phase()
        cols = ((w * 0.25, 372), (w * 0.75, 372)) if self.portrait else ((51, cy - 36), (w - 51, cy - 36))
        self._column(d, *cols[0], "TODAY", str(n), "session" if n == 1 else "sessions")
        self._column(d, *cols[1], "NEXT", PHASES[nxt][3], f"{int(self._length(nxt) // 60)} min")
        return img

    # ------------------------------------------------------------ settings
    def build_settings(self):
        w, form = panel(self)

        task = QLineEdit(self.cfg["task"])
        task.setPlaceholderText("What are you working on? (optional)")
        task.textChanged.connect(lambda v: self.set("task", v))
        form.addRow("Task:", task)

        row = QHBoxLayout()
        for key, label, lo, hi in (("work", "Focus", 1, 180), ("short", "Break", 1, 60), ("long", "Long break", 1, 120)):
            sb = QSpinBox()
            sb.setRange(lo, hi)
            sb.setPrefix(label + " ")
            sb.setSuffix(" min")
            sb.setValue(int(self.cfg[key]))
            sb.valueChanged.connect(lambda v, k=key: (self.set(k, v), self.lengths_changed()))
            row.addWidget(sb)
        form.addRow("Lengths:", row)

        rounds = QSpinBox()
        rounds.setRange(2, 8)
        rounds.setValue(self._rounds())
        rounds.valueChanged.connect(lambda v: self.set("rounds", v))
        form.addRow("Long break after:", rounds)

        for key, label in (("auto", "Start the next phase automatically"), ("beep", "Beep and notify at each change")):
            cb = QCheckBox(label)
            cb.setChecked(bool(self.cfg[key]))
            cb.toggled.connect(lambda v, k=key: self.set(k, v))
            form.addRow("", cb)

        controls = QHBoxLayout()
        start, skip, reset = QPushButton("Start"), QPushButton("Skip"), QPushButton("Reset")
        for b in (start, skip, reset):
            controls.addWidget(b)
        form.addRow("", controls)
        status = QLabel()
        form.addRow("Now:", status)

        def update():
            self._tick()
            left = self.remaining()
            start.setText("Pause" if self.running else ("Resume" if left < self._length(self.phase) else "Start"))
            n = self.today_count()
            status.setText(f"{PHASES[self.phase][3]} · {fmt_clock(math.ceil(left))} · "
                           f"{n} session{'' if n == 1 else 's'} today")

        start.clicked.connect(lambda: (self.pause() if self.running else self.start(), update()))
        skip.clicked.connect(lambda: (self.skip(), update()))
        reset.clicked.connect(lambda: (self.reset(), update()))
        t = QTimer(w)
        t.timeout.connect(update)
        t.start(250)
        update()
        return w
