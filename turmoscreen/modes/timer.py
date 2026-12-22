"""Countdown timer with a progress ring, and a stopwatch with laps."""
import math
import threading
import time
from datetime import datetime

import numpy as np
from PIL import Image, ImageDraw
from PySide6.QtCore import QTimer, Signal, QObject
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton,
                               QSpinBox, QCheckBox)

from ..draw import APPLE_ORANGE, draw_mono, fmt_clock, mono_width
from ..fonts import font
from .base import Mode, panel

BG = (16, 16, 16)
TRACK = (48, 48, 48)
FG = (255, 255, 255)
MUTED = (152, 152, 157)
RED = (255, 69, 58)
GREEN = (48, 209, 88)

RING_R = 128      # mid radius of the ring
RING_W = 14


_ring = {}


def _ring_map():
    """The ring's pixels, worked out once: (size, their indexes, how much of each is ring, angle 0..1, x, y)."""
    if not _ring:
        size = RING_R * 2 + RING_W + 6
        yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) - (size - 1) / 2
        cover = np.clip(RING_W / 2 + 0.5 - np.abs(np.hypot(xx, yy) - RING_R), 0, 1).ravel()
        at = np.flatnonzero(cover)
        x, y = xx.ravel()[at], yy.ravel()[at]
        _ring["map"] = size, at, cover[at], (np.arctan2(x, -y) / (2 * np.pi)) % 1.0, x, y
    return _ring["map"]


def progress_ring(frac, color, bg):
    """Progress ring (clockwise from 12 o'clock) with round ends."""
    size, at, cover, angle, x, y = _ring_map()
    fill = (angle <= frac).astype(np.float32)
    if 0.0005 < frac < 1:
        for f in (0.0, frac):
            a = 2 * math.pi * f
            dist = np.hypot(x - math.sin(a) * RING_R, y + math.cos(a) * RING_R)
            fill = np.maximum(fill, np.clip(RING_W / 2 + 0.5 - dist, 0, 1))
    elif frac <= 0.0005:
        fill[:] = 0
    bg, track, color = (np.array(c, dtype=np.float32) for c in (bg, TRACK, color))
    ring = track + fill[:, None] * (color - track)
    px = np.empty((size * size, 3), dtype=np.uint8)
    px[:] = bg.astype(np.uint8)
    px[at] = (bg + cover[:, None] * (ring - bg) + 0.5).astype(np.uint8)
    return Image.fromarray(px.reshape(size, size, 3))


class Notifier(QObject):
    finished = Signal(str)  # the message to show when a timer runs out


class TimerMode(Mode):
    id = "timer"
    name = "Timer"
    group = "Time"
    description = "Countdown timer with a progress ring. The screen flashes when time is up."
    DEFAULTS = {"duration": 25 * 60, "label": "Focus", "beep": True}

    def __init__(self, settings):
        super().__init__(settings)
        self.running = False
        self.end = 0.0
        self.paused_left = float(self.cfg["duration"])
        self.finished_at = None
        self.notifier = Notifier()
        self._fired = False
        self._lock = threading.Lock()  # _check_done runs on both the GUI and the engine thread

    # --- control (GUI thread)
    def remaining(self):
        if self.running:
            return max(0.0, self.end - time.monotonic())
        return self.paused_left

    def start(self):
        if self.running:
            return
        if self.paused_left <= 0:
            self.paused_left = float(self.cfg["duration"])
        self.finished_at = None
        self._fired = False
        self.end = time.monotonic() + self.paused_left
        self.running = True

    def pause(self):
        if self.running:
            self.paused_left = self.remaining()
            self.running = False

    def reset(self):
        self.running = False
        self.finished_at = None
        self.paused_left = float(self.cfg["duration"])

    def set_duration(self, seconds):
        self.set("duration", int(max(1, seconds)))
        if not self.running:
            self.reset()

    def _check_done(self):
        with self._lock:
            if not (self.running and time.monotonic() >= self.end):
                return
            self.running = False
            self.paused_left = 0.0
            self.finished_at = time.monotonic()
            fire, self._fired = not self._fired, True
        if fire:
            self.notifier.finished.emit(f"{self.cfg['label'] or 'Timer'}: time's up!")

    def fps(self):
        if self.running:
            return 60.0
        if self.finished_at and time.monotonic() - self.finished_at < 60:
            return 4.0
        return 2.0

    def render(self, now):
        self._check_done()
        left = self.remaining()
        total = max(1.0, float(self.cfg["duration"]))
        done = self.finished_at is not None
        flashing = done and time.monotonic() - self.finished_at < 60
        bg = BG
        if flashing and int((time.monotonic() - self.finished_at) * 2) % 2 == 0:
            bg = (90, 20, 16)
        w, h = self.size
        cx, cy = w // 2, h // 2
        img = Image.new("RGB", (w, h), bg)
        color = RED if done else (APPLE_ORANGE if self.running else MUTED)
        ring = progress_ring(1.0 if done else min(1.0, left / total), color, bg)
        img.paste(ring, (cx - ring.width // 2, cy - ring.height // 2))
        d = ImageDraw.Draw(img)
        d.text((cx, cy - 44), (self.cfg["label"] or "Timer").upper(), font=font(16, "semibold"), fill=MUTED,
               anchor="ms")
        if done:
            d.text((cx, cy + 24), "Time's up", font=font(44, "bold"), fill=FG, anchor="ms")
        else:
            txt = fmt_clock(math.ceil(left))
            size = 64 if len(txt) <= 5 else 50
            draw_mono(d, (cx, cy + 26), txt, font(size, "bold"), FG, anchor="ms")
        if self.running:
            sub = "ends " + datetime.fromtimestamp(time.time() + left).strftime("%H:%M")
        elif done:
            sub = fmt_clock(total) + " done"
        elif left < total:
            sub = "paused"
        else:
            sub = fmt_clock(total)
        d.text((cx, cy + 60), sub, font=font(16), fill=MUTED, anchor="ms")
        return img

    def build_settings(self):
        w, form = panel(self)

        label = QLineEdit(self.cfg["label"])
        label.textChanged.connect(lambda v: self.set("label", v))
        form.addRow("Label:", label)

        dur = int(self.cfg["duration"])
        boxes = []
        row = QHBoxLayout()
        for maximum, value, suffix in ((23, dur // 3600, " h"), (59, dur % 3600 // 60, " m"), (59, dur % 60, " s")):
            sb = QSpinBox()
            sb.setRange(0, maximum)
            sb.setValue(value)
            sb.setSuffix(suffix)
            boxes.append(sb)
            row.addWidget(sb)

        def apply_duration():
            self.set_duration(boxes[0].value() * 3600 + boxes[1].value() * 60 + boxes[2].value())

        for sb in boxes:
            sb.valueChanged.connect(apply_duration)
        form.addRow("Duration:", row)

        presets = QGridLayout()
        for i, m in enumerate((1, 3, 5, 10, 15, 25, 30, 60)):
            b = QPushButton(f"{m} min")

            def pick(_=False, m=m):
                for sb, v in zip(boxes, (m // 60, m % 60, 0)):
                    sb.blockSignals(True)
                    sb.setValue(v)
                    sb.blockSignals(False)
                self.set_duration(m * 60)

            b.clicked.connect(pick)
            presets.addWidget(b, i // 4, i % 4)
        form.addRow("Presets:", presets)

        beep = QCheckBox("Beep and notify when done")
        beep.setChecked(bool(self.cfg["beep"]))
        beep.toggled.connect(lambda v: self.set("beep", v))
        form.addRow("", beep)

        controls = QHBoxLayout()
        start = QPushButton("Start")
        start.setDefault(True)
        reset = QPushButton("Reset")
        controls.addWidget(start)
        controls.addWidget(reset)
        form.addRow("", controls)
        status = QLabel()
        form.addRow("Remaining:", status)

        def toggle():
            self.pause() if self.running else self.start()
            update()

        def update():
            self._check_done()
            start.setText("Pause" if self.running else ("Resume" if 0 < self.remaining() < self.cfg["duration"]
                                                        else "Start"))
            status.setText(fmt_clock(math.ceil(self.remaining())))

        start.clicked.connect(toggle)
        reset.clicked.connect(lambda: (self.reset(), update()))
        t = QTimer(w)
        t.timeout.connect(update)
        t.start(250)
        update()
        return w


class StopwatchMode(Mode):
    id = "stopwatch"
    name = "Stopwatch"
    group = "Time"
    description = "Stopwatch with laps."

    def __init__(self, settings):
        super().__init__(settings)
        self.running = False
        self.start_t = 0.0
        self.acc = 0.0
        self.laps = []  # cumulative times

    def elapsed(self):
        return self.acc + (time.monotonic() - self.start_t if self.running else 0.0)

    def start_stop(self):
        if self.running:
            self.acc = self.elapsed()
            self.running = False
        else:
            self.start_t = time.monotonic()
            self.running = True

    def lap_reset(self):
        if self.running:
            self.laps.append(self.elapsed())
        else:
            self.acc = 0.0
            self.laps = []

    def fps(self):
        return 60.0 if self.running else 2.0

    def render(self, now):
        w, h = self.size
        p = self.portrait
        img = Image.new("RGB", (w, h), BG)
        d = ImageDraw.Draw(img)
        e = self.elapsed()
        d.text((w / 2, 56 if p else 40), "STOPWATCH", font=font(16, "semibold"), fill=MUTED, anchor="ms")
        # The hundredths change on every frame, so they are small: that is what lets them run at 60 fps.
        txt, cents = fmt_clock(e, hundredths=True).split(".")
        big = (76 if len(txt) <= 5 else 54) if p else (104 if len(txt) <= 5 else 78)
        f, fs = font(big, "bold"), font(26, "bold")
        color = FG if self.running or e == 0 else APPLE_ORANGE
        tw, sw = mono_width(f, txt)[0], mono_width(fs, "00")[0]
        x, y = (w - tw - sw - 8) / 2, 154 if p else 138
        draw_mono(d, (x, y), txt, f, color, anchor="ls")
        draw_mono(d, (x + tw + 8, y), cents, fs, APPLE_ORANGE if self.running else MUTED, anchor="ls")
        if not self.laps:
            d.text((w / 2, 240 if p else 200), "Start/Lap from the app", font=font(17), fill=MUTED, anchor="ms")
            return img
        laps = [(i + 1, t - (self.laps[i - 1] if i else 0.0), t) for i, t in enumerate(self.laps)]
        splits = [l[1] for l in laps]
        best, worst = min(splits), max(splits)
        y = 222 if p else 178
        m = 20 if p else 40
        d.line((m, y - 20, w - m, y - 20), fill=TRACK, width=1)
        f = font(18 if p else 19)
        for n, split, cum in reversed(laps[-(6 if p else 4):]):
            col = FG
            if len(laps) > 1 and split == best:
                col = GREEN
            elif len(laps) > 1 and split == worst:
                col = RED
            d.text((m + 4, y), f"Lap {n}", font=f, fill=col, anchor="ls")
            draw_mono(d, (w * 0.62, y), fmt_clock(split, hundredths=True), f, col, anchor="rs")
            draw_mono(d, (w - m - 4, y), fmt_clock(cum, hundredths=True), f, MUTED, anchor="rs")
            y += 38 if p else 34
        return img

    def build_settings(self):
        w, form = panel(self)
        row = QHBoxLayout()
        ss = QPushButton("Start")
        lr = QPushButton("Reset")
        row.addWidget(ss)
        row.addWidget(lr)
        form.addRow("", row)
        laps = QListWidget()
        laps.setMaximumHeight(140)
        form.addRow("Laps:", laps)

        def update():
            ss.setText("Stop" if self.running else ("Resume" if self.elapsed() else "Start"))
            lr.setText("Lap" if self.running else "Reset")
            if laps.count() != len(self.laps):
                laps.clear()
                prev = 0.0
                for i, t in enumerate(self.laps):
                    laps.insertItem(0, f"Lap {i + 1}   {fmt_clock(t - prev, hundredths=True)}"
                                       f"   ({fmt_clock(t, hundredths=True)})")
                    prev = t

        ss.clicked.connect(lambda: (self.start_stop(), update()))
        lr.clicked.connect(lambda: (self.lap_reset(), update()))
        t = QTimer(w)
        t.timeout.connect(update)
        t.start(200)
        update()
        return w
