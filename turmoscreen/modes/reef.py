"""Token Reef: an aquarium in which every AI model used today is a fish."""
import math
import random

import numpy as np
from PIL import Image, ImageDraw
from PySide6.QtWidgets import QCheckBox, QSpinBox

from ..draw import blend, fmt_tokens, pretty_model
from ..fonts import font
from .base import Mode, panel

SS = 4
MOVE_TILES = 110   # 4x4 tiles that fish may repaint per frame
WATER = ((16, 72, 112), (8, 24, 56))
SAND = (120, 104, 80)
WARM = ((240, 136, 88), (248, 176, 88), (232, 96, 80), (248, 208, 120))       # Claude's models
COOL = ((104, 216, 176), (96, 176, 232), (152, 224, 136), (136, 152, 240))    # opencode's models
EXAMPLES = [("clownfish", 4e6, WARM[0]), ("damsel", 2e6, COOL[1]), ("wrasse", 8e6, COOL[0]), ("goby", 1e6, WARM[1])]


def fish_sprite(length, color, wag):
    """A fish swimming to the right as (image, mask); wag -1..1 bends the tail."""
    h = int(length * 0.62)
    w = length + 4
    img, mask = Image.new("RGB", (w * SS, h * SS), color), Image.new("L", (w * SS, h * SS), 0)
    d, m = ImageDraw.Draw(img), ImageDraw.Draw(mask)
    k = length * SS
    cy = h * SS / 2
    body = (k * 0.26, cy - k * 0.2, k * 0.98, cy + k * 0.2)
    tail = [(k * 0.34, cy), (k * 0.03, cy - k * 0.2 + wag * k * 0.07), (k * 0.1, cy + wag * k * 0.05),
            (k * 0.03, cy + k * 0.2 + wag * k * 0.07)]
    fin = [(k * 0.45, cy - k * 0.16), (k * 0.58, cy - k * 0.3), (k * 0.76, cy - k * 0.15)]
    dark = blend(color, (0, 0, 0), 0.28)
    for shape in (tail, fin):
        d.polygon(shape, fill=dark)
        m.polygon(shape, fill=255)
    d.ellipse(body, fill=color)
    m.ellipse(body, fill=255)
    d.pieslice((body[0], cy - k * 0.13, body[2], cy + k * 0.2), 10, 170, fill=blend(color, (255, 255, 255), 0.35))
    for x in (0.5, 0.64):
        d.rectangle((k * x, cy - k * 0.17, k * (x + 0.045), cy + k * 0.17), fill=blend(color, (255, 255, 255), 0.6))
    d.ellipse((k * 0.8, cy - k * 0.09, k * 0.89, cy), fill=(248, 248, 248))
    d.ellipse((k * 0.835, cy - k * 0.07, k * 0.885, cy - k * 0.02), fill=(16, 16, 24))
    return img.resize((w, h), Image.LANCZOS), mask.resize((w, h), Image.LANCZOS)


class ReefMode(Mode):
    id = "reef"
    name = "Token Reef"
    group = "Ambient"
    shows_agents = True
    description = ("An aquarium of today's AI models: every model is a fish, and the more tokens it used the bigger it "
                   "gets. Warm colours are Claude's, cool ones opencode's. They race and blow bubbles while working.")
    DEFAULTS = {"names": True, "most": 7}

    def __init__(self, settings):
        super().__init__(settings)
        self._sprites = {}
        self._swim = {}    # name -> [x, direction, lane]
        self._last = None
        self._static = self._sig = None
        self._bubbles = []

    def activate(self):
        for mode, _, _, _ in self.agents():
            mode.watch()

    def fps(self):
        return 60.0

    def _school(self, now):
        """[(name, tokens, colour, working)], biggest first."""
        out = []
        for (_, s, _, _), colors in zip(self.agents(), (WARM, COOL)):
            for i, m in enumerate(s.models[:6]):
                if not getattr(s, "models_week", False):
                    out.append((m[0], m[1], colors[i % len(colors)], s.active(now) and m[0] == s.model))
        out.sort(key=lambda f: -f[1])
        return out[:max(1, min(9, int(self.cfg["most"])))] or [(*e, False) for e in EXAMPLES]

    def _sprite(self, length, color, phase, left):
        key = (length, color, phase, left)
        if key not in self._sprites:
            if len(self._sprites) > 400:
                self._sprites.clear()
            img, mask = fish_sprite(length, color, (-1, 0, 1, 0)[phase])
            if left:
                img, mask = (i.transpose(Image.FLIP_LEFT_RIGHT) for i in (img, mask))
            self._sprites[key] = img, mask
        return self._sprites[key]

    def _floor(self):
        return self.size[1] - (64 if self.cfg["names"] else 26)

    def _draw_still(self, school):
        w, h = self.size
        a = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
        water = np.array(WATER[0], np.float32) * (1 - a) + np.array(WATER[1], np.float32) * a
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        rays = np.clip(np.sin((xx + yy * 0.45) / 38) * np.sin((xx + yy * 0.45) / 91 + 1), 0, 1) * (1 - yy / h) ** 2
        img = Image.fromarray(np.clip(water + rays[..., None] * np.array((26, 44, 48)), 0, 255).astype(np.uint8))
        d = ImageDraw.Draw(img)
        floor, rng = self._floor(), random.Random(4)
        d.polygon([(x, floor + 5 * math.sin(x / 41)) for x in range(0, w + 9, 8)] + [(w, h), (0, h)], fill=SAND)
        for i in range(9):  # plants and coral, standing still so the fish can have the bandwidth
            x, tall = (i + rng.uniform(0.2, 0.8)) * w / 9, rng.uniform(22, 62)
            c = rng.choice(((56, 136, 96), (200, 88, 120), (216, 136, 72), (120, 96, 184)))
            c = blend(c, WATER[1], 0.25)
            if i % 2:
                for k in range(3):
                    pts = [(x + (k - 1) * 6 + math.sin(t * 0.9 + k + i) * 4, floor + 4 - t * tall / 6) for t in range(7)]
                    d.line(pts, fill=c, width=3, joint="curve")
            else:
                for ang in (-0.7, -0.25, 0.2, 0.65):
                    d.line((x, floor + 6, x + math.sin(ang) * tall * 0.8, floor + 6 - math.cos(ang) * tall * 0.8), fill=c, width=5)
                    ex, ey = x + math.sin(ang) * tall * 0.8, floor + 6 - math.cos(ang) * tall * 0.8
                    d.ellipse((ex - 4, ey - 4, ex + 4, ey + 4), fill=c)
        if self.cfg["names"]:
            f, cols = font(12, "semibold"), 2 if self.portrait else 3
            for i, (name, tokens, color, _) in enumerate(school[:cols * 2]):
                x, y = 12 + (i % cols) * (w - 16) / cols, h - 28 + (i // cols) * 18
                d.ellipse((x, y - 9, x + 9, y), fill=color)
                room = int((w - 16) / cols) - 20
                text = pretty_model(name) + " " + fmt_tokens(tokens)
                while text and f.getlength(text) > room:
                    name = name[:-1]
                    text = pretty_model(name) + "… " + fmt_tokens(tokens)
                    if len(name) < 4:
                        break
                d.text((x + 14, y), text, font=f, fill=(248, 244, 232), anchor="ls")
        return img

    def render(self, now):
        w, h = self.size
        school = self._school(now)
        sig = (self.size, self.cfg["names"], tuple((n, fmt_tokens(t)) for n, t, _, _ in school))
        if sig != self._sig:
            self._static, self._sig = self._draw_still(school), sig
        img = self._static.copy()
        d = ImageDraw.Draw(img)
        dt = 0.0 if self._last is None else max(0.0, min(0.1, now - self._last))
        self._last = now
        most, floor = max(t for _, t, _, _ in school), self._floor()
        self._bubbles = [b for b in self._bubbles if b[1] > 4]
        for b in self._bubbles:
            b[1] -= dt * 46
            x = b[0] + math.sin(b[1] / 11) * 3
            d.ellipse((x - b[2], b[1] - b[2], x + b[2], b[1] + b[2]), outline=(176, 216, 232))
        fish = []
        for i, (name, tokens, color, working) in enumerate(school):
            length = int(22 + 34 * (max(1, tokens) / most) ** 0.4)
            lane = 34 + (floor - 76) * ((i * 0.618) % 1.0)
            st = self._swim.setdefault(name, [(i * 0.377 % 1.0) * w, 1 if i % 2 else -1, None])
            speed = (58 if working else 15 + 5 * (i % 3)) * (1.1 - length / 160)
            st[0] += st[1] * speed * dt
            if st[0] > w + 6 or st[0] < -length - 10:
                st[1] = -1 if st[0] > w else 1
            want = (round(st[0]), round(lane + math.sin(now * 0.7 + i * 1.9) * 7), int(now * (8 if working else 3) + i) % 4)
            behind = 99 if st[2] is None else abs(want[0] - st[2][0]) + abs(want[1] - st[2][1]) + (want[2] != st[2][2]) * 0.6
            fish.append((name, length, color, working, st, want, behind))
        # A moving fish repaints most of itself. They take turns, the one that is furthest behind first, so that
        # each frame is small enough to arrive complete.
        room = MOVE_TILES
        for name, length, color, working, st, want, behind in sorted(fish, key=lambda f: -f[6]):
            cost = length * length * 0.62 / 16 + 14
            if behind and (room >= cost or st[2] is None or room == MOVE_TILES):
                st[2] = want
                room -= cost
        for name, length, color, working, st, _, _ in reversed(fish):
            x, y, wag = st[2]
            sprite, mask = self._sprite(length, color, wag, st[1] < 0)
            img.paste(sprite, (x, y), mask)
            if working and random.random() < dt * 1.6 and len(self._bubbles) < 4:
                self._bubbles.append([x + (length if st[1] > 0 else 0), y + length * 0.25, random.choice((2, 3))])
        return img

    def build_settings(self):
        w, form = panel(self)
        names = QCheckBox("Name the fish")
        names.setChecked(bool(self.cfg["names"]))
        names.toggled.connect(lambda v: self.set("names", v))
        form.addRow("", names)
        most = QSpinBox()
        most.setRange(1, 9)
        most.setValue(int(self.cfg["most"]))
        most.valueChanged.connect(lambda v: self.set("most", v))
        form.addRow("At most:", most)
        return w
