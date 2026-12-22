"""Code Rain: glyphs falling down the screen, and now and then a word of your own."""
import random

from PIL import Image, ImageDraw
from PySide6.QtWidgets import QComboBox, QLineEdit, QSlider
from PySide6.QtCore import Qt

from ..draw import blend
from ..fonts import font
from .base import Mode, panel

CELL_W, CELL_H = 12, 16
BG = (0, 8, 8)
PALETTES = {"matrix": (56, 232, 112), "claude": (240, 136, 96), "opencode": (104, 216, 176), "ice": (120, 184, 248),
            "rose": (248, 112, 160)}
GLYPHS = "01234789{}[]<>()=+*/;:$#&%!?abcdefhkmnrstuxyzTFRXZ"
FADE = ((1.0, 0.8), (0.35, 1.6))    # brightness of the trail and how long it lasts; each step is one repaint
MAX_STEPS = 270                     # glyph repaints per second the link can carry


class RainMode(Mode):
    id = "rain"
    name = "Code Rain"
    group = "Ambient"
    description = "Falling code. Type a few words and they appear hidden in the rain."
    DEFAULTS = {"palette": "matrix", "words": "", "amount": 80}

    def __init__(self, settings):
        super().__init__(settings)
        self._img = self._key = None
        self._drops = []
        self._cells = {}      # (col, row) -> [glyph, fade step, next change]
        self._rng = random.Random()
        self._tiles = {}
        self._last = None

    def fps(self):
        return 60.0

    def _tile(self, glyph, step, color):
        key = (glyph, step, color)
        if key not in self._tiles:
            img = Image.new("RGB", (CELL_W, CELL_H), BG)
            if step < len(FADE) + 1:
                c = (232, 255, 240) if step == 0 else blend(BG, color, FADE[step - 1][0])
                ImageDraw.Draw(img).text((CELL_W / 2, CELL_H / 2), glyph, font=font(14, "bold"), fill=c, anchor="mm")
            self._tiles[key] = img
        return self._tiles[key]

    def _new_drop(self, cols, now):
        words = [w for w in self.cfg["words"].split() if w]
        word = self._rng.choice(words) if words and self._rng.random() < 0.3 else None
        used = {d["col"] for d in self._drops}
        free = [c for c in range(cols) if c not in used]
        if free:
            self._drops.append({"col": self._rng.choice(free), "row": 0, "next": now, "word": word, "i": 0,
                                "every": 1 / self._rng.uniform(7, 15), "start": self._rng.randrange(1, 6)})

    def render(self, now):
        w, h = self.size
        color = PALETTES.get(self.cfg["palette"], PALETTES["matrix"])
        key = (self.size, color)
        if key != self._key:
            self._img, self._key = Image.new("RGB", (w, h), BG), key
            self._drops, self._cells = [], {}
        cols, rows = w // CELL_W, h // CELL_H
        if self._last is not None and not 0 <= now - self._last < 2:
            for drop in self._drops:
                drop["next"] = now
            for c in self._cells.values():
                c[2] = now
        self._last = now
        want = max(2, int(self.cfg["amount"]) * MAX_STEPS / 100 / (11 * (len(FADE) + 2)))
        if len(self._drops) < want and self._rng.random() < 0.12:
            self._new_drop(cols, now)
        img = self._img
        left = 3  # glyphs per frame: what fits in 1/60 s. New glyphs first; a trail that fades later is not noticed
        for drop in list(self._drops):
            if now < drop["next"] or not left:
                continue
            if drop["word"] and drop["start"] <= drop["row"] < drop["start"] + len(drop["word"]):
                glyph = drop["word"][drop["row"] - drop["start"]]
            else:
                glyph = self._rng.choice(GLYPHS)
            pos = (drop["col"], drop["row"])
            self._cells[pos] = [glyph, 0, now + drop["every"]]
            img.paste(self._tile(glyph, 0, color), (pos[0] * CELL_W, pos[1] * CELL_H))
            left -= 1
            drop["row"] += 1
            drop["next"] = max(now, drop["next"] + drop["every"])
            if drop["row"] >= rows:
                self._drops.remove(drop)
        for pos, cell in list(self._cells.items()):
            if left and now >= cell[2]:
                cell[1] += 1
                cell[2] = now + (FADE[cell[1] - 1][1] if cell[1] <= len(FADE) else 0)
                img.paste(self._tile(cell[0], cell[1], color), (pos[0] * CELL_W, pos[1] * CELL_H))
                left -= 1
                if cell[1] > len(FADE):
                    del self._cells[pos]
        return img.copy()

    def build_settings(self):
        w, form = panel(self)
        palette = QComboBox()
        for k in PALETTES:
            palette.addItem(k.capitalize(), k)
        palette.setCurrentIndex(max(0, palette.findData(self.cfg["palette"])))
        palette.currentIndexChanged.connect(lambda: self.set("palette", palette.currentData()))
        form.addRow("Colors:", palette)
        words = QLineEdit(self.cfg["words"])
        words.setPlaceholderText("e.g. your name, a project, HELLO")
        words.textChanged.connect(lambda v: self.set("words", v))
        form.addRow("Hidden words:", words)
        amount = QSlider(Qt.Orientation.Horizontal)
        amount.setRange(10, 100)
        amount.setValue(int(self.cfg["amount"]))
        amount.valueChanged.connect(lambda v: self.set("amount", v))
        form.addRow("Amount:", amount)
        return w
