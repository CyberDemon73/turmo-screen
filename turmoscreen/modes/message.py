"""Message mode: show your own text, sized to fill the screen."""
import numpy as np
from PIL import Image, ImageDraw
from PySide6.QtWidgets import QCheckBox, QComboBox, QPlainTextEdit

from ..fonts import font
from .base import Mode, panel

THEMES = {
    "dark": ((16, 16, 16), (248, 248, 248)),
    "claude": ((217, 119, 87), (255, 255, 255)),
    "light": ((242, 242, 247), (28, 28, 30)),
    "red": ((200, 30, 40), (255, 255, 255)),
    "green": ((30, 140, 70), (255, 255, 255)),
    "blue": ((10, 90, 200), (255, 255, 255)),
}


SHINE_EVERY, SHINE_SECONDS = 6.0, 2.6


class MessageMode(Mode):
    id = "message"
    name = "Message"
    group = "Tools"
    description = "Show your own text, like “In a meeting” or “Do not disturb”."
    DEFAULTS = {"text": "Do not disturb", "theme": "red", "shine": True}

    def __init__(self, settings):
        super().__init__(settings)
        self._key = None
        self._img = self._mask = self._bright = None

    def fps(self):
        return 60.0 if self.cfg["shine"] else 2.0

    def render(self, now):
        key = (self.cfg["text"], self.cfg["theme"], self.size)
        if key != self._key:
            bg, fg = THEMES.get(self.cfg["theme"], THEMES["dark"])
            w, h = self.size
            img = Image.new("RGB", (w, h), bg)
            d = ImageDraw.Draw(img)
            text = self.cfg["text"].strip() or " "
            if self.portrait and "\n" not in text and len(text.split()) > 1:
                text = "\n".join(text.split())  # one word per line suits a tall screen
            size = 140
            while size > 12:
                f = font(size, "bold")
                l, t, r, b = d.multiline_textbbox((0, 0), text, font=f, spacing=size // 6, align="center")
                if r - l <= w - 32 and b - t <= h - 40:
                    break
                size -= 4
            d.multiline_text((w / 2, h / 2), text, font=font(size, "bold"), fill=fg, anchor="mm",
                             spacing=size // 6, align="center")
            self._img, self._key = img, key
            # Everything the glint needs: where the letters are, and what they look like when lit
            dark = sum(fg) < 380
            glow = tuple(min(255, c + 110) for c in fg) if dark else tuple(int(c * 0.45 + b * 0.55) for c, b in zip(fg, bg))
            a = np.asarray(img, dtype=np.float32)
            span = np.array(fg, dtype=np.float32) - bg
            self._mask = np.clip((a - bg) @ span / max(1.0, float(span @ span)), 0, 1)
            self._bright = np.array(glow, dtype=np.float32) - fg
        if not self.cfg["shine"]:
            return self._img
        return self._shine(now)

    def _shine(self, now):
        """A narrow slanted light crosses the text every few seconds. Only the strip it touches changes."""
        w, h = self.size
        t = (now % SHINE_EVERY) / SHINE_SECONDS
        if t >= 1:
            return self._img
        x = -60 + (w + 120 + h * 0.3) * t
        x0, x1 = max(0, int(x - h * 0.3 - 14)), min(w, int(x + 14))
        if x1 <= x0:
            return self._img
        yy, xx = np.mgrid[0:h, x0:x1]
        light = np.clip(1 - np.abs(xx - (x - yy * 0.3)) / 11, 0, 1) * self._mask[:, x0:x1]
        px = np.asarray(self._img).copy()
        px[:, x0:x1] = np.clip(px[:, x0:x1] + light[..., None] * self._bright, 0, 255).astype(np.uint8)
        return Image.fromarray(px)

    def build_settings(self):
        w, form = panel(self)
        text = QPlainTextEdit(self.cfg["text"])
        text.setMaximumHeight(90)
        text.textChanged.connect(lambda: self.set("text", text.toPlainText()))
        form.addRow("Text:", text)
        theme = QComboBox()
        for k in THEMES:
            theme.addItem(k.capitalize(), k)
        theme.setCurrentIndex(max(0, theme.findData(self.cfg["theme"])))
        theme.currentIndexChanged.connect(lambda: self.set("theme", theme.currentData()))
        form.addRow("Colors:", theme)
        shine = QCheckBox("A light glides through the letters")
        shine.setChecked(bool(self.cfg["shine"]))
        shine.toggled.connect(lambda v: self.set("shine", v))
        form.addRow("", shine)
        return w
