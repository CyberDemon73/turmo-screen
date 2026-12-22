"""Orbit mode: a small solar system, built to move at the panel's full 60 fps.

The link carries about 228 KB/s and every separate update costs ~0.7 ms, so a frame at 60 fps can only
change a handful of small areas. Here only the planets move, a pixel or so at a time, and everything else
(stars, sun, orbit lines) never changes: that is what keeps it fluid.
"""
import math
import random

from PIL import Image, ImageDraw
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox

from .base import Mode, panel

BG = (8, 8, 16)
RING = (32, 36, 48)
SUN = (248, 200, 80)
# orbit radius (fraction of the half-width), drawn radius in px, colour, seconds per turn at speed 1
PLANETS = (
    (0.17, 3, (200, 168, 136), 7.0),
    (0.29, 4, (248, 160, 72), 13.0),
    (0.43, 5, (72, 160, 248), 22.0),
    (0.57, 4, (232, 88, 64), 36.0),
    (0.76, 8, (216, 176, 120), 70.0),
    (0.93, 6, (120, 208, 216), 120.0),
)


class OrbitMode(Mode):
    id = "orbit"
    name = "Orbit"
    group = "Ambient"
    description = ("A small solar system in motion. Built for this screen's limits: only the planets change "
                   "from frame to frame, so it runs at a fluid 60 fps.")
    DEFAULTS = {"speed": 1.0, "rings": True, "planets": len(PLANETS)}

    def __init__(self, settings):
        super().__init__(settings)
        self._bg_key = None
        self._bg = None

    def fps(self):
        return 60.0

    def _axes(self, a):
        """Half-width and half-height in px of the orbit with relative radius `a`."""
        w, h = self.size
        return a * (w / 2 - 12), a * (h / 2 - 12)

    def _planets(self):
        return PLANETS[:max(1, min(len(PLANETS), int(self.cfg["planets"])))]

    def _background(self):
        key = (self.size, self.cfg["rings"], self.cfg["planets"])
        if key != self._bg_key:
            w, h = self.size
            img = Image.new("RGB", (w, h), BG)
            d = ImageDraw.Draw(img)
            rng = random.Random(42)
            for _ in range(70):
                x, y, v = rng.randrange(w), rng.randrange(h), rng.choice((64, 96, 136, 184))
                d.point((x, y), fill=(v, v, v + 8))
            cx, cy = w // 2, h // 2
            if self.cfg["rings"]:
                for a, _, _, _ in self._planets():
                    rx, ry = self._axes(a)
                    d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), outline=RING)
            for r, col in ((20, (56, 40, 24)), (16, (120, 88, 40)), (12, SUN)):
                d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col)
            self._bg, self._bg_key = img, key
        return self._bg

    def render(self, now):
        img = self._background().copy()
        d = ImageDraw.Draw(img)
        w, h = self.size
        cx, cy = w // 2, h // 2
        speed = max(0.1, min(10.0, float(self.cfg["speed"])))
        for i, (a, r, color, period) in enumerate(self._planets()):
            rx, ry = self._axes(a)
            angle = 2 * math.pi * (now * speed / period + i * 0.37)
            x, y = round(cx + math.cos(angle) * rx), round(cy + math.sin(angle) * ry)
            d.ellipse((x - r, y - r, x + r, y + r), fill=color)
        return img

    def build_settings(self):
        w, form = panel(self)
        speed = QDoubleSpinBox()
        speed.setRange(0.1, 10.0)
        speed.setSingleStep(0.5)
        speed.setSuffix("×")
        speed.setValue(float(self.cfg["speed"]))
        speed.valueChanged.connect(lambda v: self.set("speed", v))
        form.addRow("Speed:", speed)
        count = QComboBox()
        for n in range(1, len(PLANETS) + 1):
            count.addItem(f"{n} planet{'' if n == 1 else 's'}", n)
        count.setCurrentIndex(max(0, count.findData(int(self.cfg["planets"]))))
        count.currentIndexChanged.connect(lambda: self.set("planets", count.currentData()))
        form.addRow("Show:", count)
        rings = QCheckBox("Draw the orbit lines")
        rings.setChecked(bool(self.cfg["rings"]))
        rings.toggled.connect(lambda v: self.set("rings", v))
        form.addRow("", rings)
        return w
