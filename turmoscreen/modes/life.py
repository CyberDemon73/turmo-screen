"""Life mode: Conway's Game of Life as a calm, ever-changing ambient screen.

Each cell is one 4x4 dot on an 8 px grid: exactly one of the driver's update tiles, the cheapest thing the
slow USB link can repaint. The simulation also waits for the panel, so it never falls behind and smears.
"""
import numpy as np
from PIL import Image, ImageDraw
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QPushButton, QSlider, QSpinBox

from ..fonts import font
from .base import Mode, panel

CELL = 8            # grid pitch in pixels
DOT = 4             # drawn size of a cell: one driver tile (see device.TILE)
CELL_SEND_SECONDS = 0.0006  # panel time per changed cell: an update costs ~0.75 ms, neighbours share one
SLOT = 12           # the "ships" scene puts one spaceship in each chosen SLOT x SLOT block of cells
GLIDER = ("010", "001", "111")
LWSS = ("01001", "10000", "10001", "11110")
SCENES = {"ships": "Spaceships (few changes, fast)", "soup": "Random soup (busy, slower)"}
BG = (16, 16, 16)
PALETTES = {  # newborn, young, old (all exact panel shades)
    "ember": ((248, 224, 160), (248, 136, 72), (160, 56, 40)),
    "ocean": ((200, 240, 248), (72, 168, 232), (32, 80, 152)),
    "forest": ((216, 248, 168), (88, 200, 104), (32, 112, 72)),
    "mono": ((248, 248, 248), (176, 176, 176), (96, 96, 96)),
}
YOUNG_AGE, OLD_AGE = 2, 12
MAX_GENERATIONS = 2000
HISTORY = 12        # recent states remembered to spot a board that stopped changing or loops


class LifeMode(Mode):
    id = "life"
    name = "Life"
    group = "Ambient"
    description = ("Conway's Game of Life: cells are born, survive and die by three simple rules. "
                   "Starts over by itself when the board settles. The screen can only repaint about a "
                   "thousand cells a second, so a busy board runs slower than the speed you set.")
    DEFAULTS = {"scene": "ships", "rate": 20, "density": 30, "palette": "ember", "generation": False}

    def __init__(self, settings):
        super().__init__(settings)
        self._rng = np.random.default_rng()
        self._alive = None
        self._age = None
        self._gen = 0
        self._seen = []
        self._next_step = 0.0
        self._reseed = False
        self._key = None
        self._img = None
        self._scene = self.cfg["scene"]

    def fps(self):
        return float(max(1, min(30, int(self.cfg["rate"]))))

    def reseed(self):
        self._reseed = True

    def _seed(self, shape):
        density = max(5, min(60, int(self.cfg["density"]))) / 100
        if self.cfg["scene"] == "soup":
            self._alive = self._rng.random(shape) < density
        else:
            self._alive = self._ships(shape, density)
        self._age = np.zeros(shape, dtype=np.int32)
        self._gen = 0
        self._seen = []
        self._reseed = False

    def _ships(self, shape, density):
        """Gliders and lightweight spaceships in random directions, each starting in its own block."""
        board = np.zeros(shape, dtype=bool)
        slots = [(r, c) for r in range(shape[0] // SLOT) for c in range(shape[1] // SLOT)]
        count = max(3, min(len(slots), round(len(slots) * density * 2)))
        for n, i in enumerate(self._rng.permutation(len(slots))[:count]):
            ship = np.array([[ch == "1" for ch in row] for row in (LWSS if n % 3 == 2 else GLIDER)])
            if self._rng.random() < 0.5:
                ship = ship.T
            if self._rng.random() < 0.5:
                ship = ship[::-1]
            if self._rng.random() < 0.5:
                ship = ship[:, ::-1]
            y, x = slots[i][0] * SLOT + 3, slots[i][1] * SLOT + 3
            board[y:y + ship.shape[0], x:x + ship.shape[1]] = ship
        return board

    def _levels(self):
        """What each cell looks like: 0 dead, 1 newborn, 2 young, 3 old."""
        return self._alive * (1 + (self._age >= YOUNG_AGE) + (self._age >= OLD_AGE))

    def _step(self):
        a = self._alive
        n = sum(np.roll(np.roll(a, dy, 0), dx, 1) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx)
        nxt = (n == 3) | (a & (n == 2))
        self._age = np.where(nxt & a, self._age + 1, 0)
        self._alive = nxt
        self._gen += 1
        state = nxt.tobytes()
        if state in self._seen or not nxt.any() or self._gen >= MAX_GENERATIONS:
            self._reseed = True
        self._seen = (self._seen + [state])[-HISTORY:]

    def render(self, now):
        w, h = self.size
        shape = (h // CELL, w // CELL)
        if self._alive is None or self._alive.shape != shape or self._reseed:
            self._seed(shape)
            self._next_step = now + 1.0  # the first picture is the biggest update: let it arrive
        elif now >= self._next_step - 0.3 / self.fps() or now < self._next_step - 60:  # slack: frames jitter
            before = self._levels()
            self._step()
            changed = int(np.count_nonzero(self._levels() != before))
            # Never run ahead of the panel: a busy board slows down by itself instead of smearing.
            self._next_step = now + max(1.0 / self.fps(), changed * CELL_SEND_SECONDS)

        if self.cfg["scene"] != self._scene:
            self._scene = self.cfg["scene"]
            self._reseed = True
        key = (self._gen, id(self._alive), self.cfg["palette"], self.cfg["generation"], self.size)
        if key == self._key:
            return self._img
        colors = np.array((BG,) + PALETTES.get(self.cfg["palette"], PALETTES["ember"]), dtype=np.uint8)
        cells = colors[self._levels()]
        px = np.empty((h, w, 3), dtype=np.uint8)
        px[:] = BG
        for dy in range(DOT):
            for dx in range(DOT):
                px[dy::CELL, dx::CELL] = cells
        img = Image.fromarray(px, "RGB")
        if self.cfg["generation"]:
            d = ImageDraw.Draw(img)
            text = f"gen {self._gen}"
            tw = d.textlength(text, font=font(13, "semibold"))
            d.rectangle((w - tw - 16, h - 24, w, h), fill=BG)
            d.text((w - 8, h - 8), text, font=font(13, "semibold"), fill=(152, 152, 160), anchor="rs")
        self._img, self._key = img, key
        return img

    def build_settings(self):
        w, form = panel(self)

        scene = QComboBox()
        for k, label in SCENES.items():
            scene.addItem(label, k)
        scene.setCurrentIndex(max(0, scene.findData(self.cfg["scene"])))
        scene.currentIndexChanged.connect(lambda: self.set("scene", scene.currentData()))
        form.addRow("Scene:", scene)

        speed = QSpinBox()
        speed.setRange(1, 30)
        speed.setSuffix(" generations / s")
        speed.setToolTip("The top speed. A busy board runs slower by itself, as fast as the screen can be updated.")
        speed.setValue(int(self.fps()))
        speed.valueChanged.connect(lambda v: self.set("rate", v))
        form.addRow("Speed:", speed)

        density = QSlider(Qt.Orientation.Horizontal)
        density.setRange(5, 60)
        density.setValue(int(self.cfg["density"]))
        density.setToolTip("How many ships, or how full the random board is, when it starts over")
        density.valueChanged.connect(lambda v: self.set("density", v))
        form.addRow("Starting cells:", density)

        palette = QComboBox()
        for k in PALETTES:
            palette.addItem(k.capitalize(), k)
        palette.setCurrentIndex(max(0, palette.findData(self.cfg["palette"])))
        palette.currentIndexChanged.connect(lambda: self.set("palette", palette.currentData()))
        form.addRow("Colors:", palette)

        gen = QCheckBox("Show the generation counter")
        gen.setChecked(bool(self.cfg["generation"]))
        gen.toggled.connect(lambda v: self.set("generation", v))
        form.addRow("", gen)

        again = QPushButton("Start over")
        again.clicked.connect(self.reseed)
        form.addRow("", again)
        return w
