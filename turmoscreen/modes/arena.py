"""AI Arena: Claude and opencode in a live tug-of-war over today's tokens."""
import math

from PIL import Image, ImageDraw
from PySide6.QtWidgets import QComboBox

from ..draw import (BG, CLAWD_COLOR, MINT, MUTED, PANEL, TEXT, draw_bot, draw_clawd, fmt_tokens)
from ..fonts import font
from .base import Mode, panel

METRICS = {"today": "Tokens today", "minute": "Tokens per minute, right now", "replies": "Replies today"}
ROPE, GOLD = (152, 128, 96), (248, 200, 72)


class ArenaMode(Mode):
    id = "arena"
    name = "AI Arena"
    group = "AI"
    shows_agents = True
    description = ("Claude and opencode pull on the same rope. The flag moves towards whoever used more tokens, and "
                   "both pull harder while they work.")
    DEFAULTS = {"metric": "today"}

    def __init__(self, settings):
        super().__init__(settings)
        self._pos = None     # flag position, -1 (Claude) to 1 (opencode)
        self._last = None
        self._static = self._sig = None

    def activate(self):
        for mode, _, _, _ in self.agents():
            mode.watch()

    def fps(self):
        return 60.0

    def _value(self, s):
        return {"minute": s.rate_1m, "replies": s.t_msgs}.get(self.cfg["metric"], s.today)

    def render(self, now):
        w, h = self.size
        sides = self.agents()
        values = [self._value(s) for _, s, _, _ in sides]
        working = [s.active(now) for _, s, _, _ in sides]
        # A hundred times as much is a full win; the scale is logarithmic or one side would always be at the edge.
        goal = 0.0 if not any(values) else max(-1.0, min(1.0, math.log10((values[1] + 1) / (values[0] + 1)) / 2))
        dt = 0.0 if self._last is None else max(0.0, min(0.2, now - self._last))
        self._last = now
        self._pos = goal if self._pos is None else self._pos + (goal - self._pos) * (1 - math.exp(-dt * 1.5))

        sig = (self.size, tuple(values), tuple(working), self.cfg["metric"], tuple(s.today for _, s, _, _ in sides),
               tuple(s.rate_1m for _, s, _, _ in sides))
        if sig != self._sig:
            self._static, self._sig = self._draw(sides, values, working), sig
        img = self._static.copy()
        d = ImageDraw.Draw(img)
        unit, y, left, right = self._geometry()
        for i, (x, draw) in enumerate(((left, draw_clawd), (right, draw_bot))):
            lean = round(math.sin(now * 9 + i) * 2) if working[i] else 0
            if draw is draw_clawd:
                draw_clawd(d, x + lean, y, unit, now, working[i], BG)
            else:
                draw_bot(d, x + lean, y, unit, now, working[i])
        self._flag(d, now, any(working))
        return img

    def _geometry(self):
        w, h = self.size
        unit = 7
        y = 96 if self.portrait else 62
        return unit, y, 14, w - 14 - 17 * unit

    def _rope(self):
        """(x0, x1, y) of the rope between the two."""
        w, h = self.size
        unit, y, left, right = self._geometry()
        if self.portrait:
            return 30, w - 30, y + 100
        return left + 16 * unit + 4, right + unit - 4, y + 44

    def _flag(self, d, now, pulling):
        x0, x1, y = self._rope()
        mid, reach = (x0 + x1) / 2, (x1 - x0) / 2 - 16
        x = mid + reach * self._pos + (math.sin(now * 5) * 1.5 if pulling else 0)
        color = MINT if self._pos > 0.02 else CLAWD_COLOR if self._pos < -0.02 else MUTED
        d.rectangle((x - 2, y - 26, x + 1, y + 8), fill=TEXT)
        d.polygon([(x + 2, y - 26), (x + 2, y - 10), (x + 18, y - 18)], fill=color)
        d.ellipse((x - 6, y - 5, x + 5, y + 6), fill=GOLD)

    def _draw(self, sides, values, working):
        w, h = self.size
        img = Image.new("RGB", (w, h), BG)
        d = ImageDraw.Draw(img)
        d.text((w / 2, 34), "AI ARENA", font=font(22, "bold"), fill=TEXT, anchor="ms")
        d.text((w / 2, 54), METRICS[self.cfg["metric"]] if self.cfg["metric"] in METRICS else "", font=font(13),
               fill=MUTED, anchor="ms")
        x0, x1, y = self._rope()
        d.line((x0, y, x1, y), fill=ROPE, width=4)
        mid = (x0 + x1) / 2
        d.line((mid, y + 12, mid, y + 22), fill=MUTED, width=2)
        base = 262 if self.portrait else 186
        for i, (_, s, name, color) in enumerate(sides):
            cx = w * (0.25 if i == 0 else 0.75)
            lead = values[i] > values[1 - i]
            d.text((cx, base), name, font=font(18, "semibold"), fill=color, anchor="ms")
            if lead:  # a crown next to the leader's name
                tw = d.textlength(name, font=font(18, "semibold"))
                c, b = cx - tw / 2 - 18, base - 1
                d.polygon([(c - 8, b), (c - 9, b - 11), (c - 4, b - 6), (c, b - 13), (c + 4, b - 6), (c + 9, b - 11),
                           (c + 8, b)], fill=GOLD)
            d.text((cx, base + 42), fmt_tokens(values[i]), font=font(36, "bold"), fill=TEXT, anchor="ms")
            rate = f"{fmt_tokens(s.rate_1m)}/min" if s.rate_1m else ("working" if working[i] else "resting")
            d.text((cx, base + 64), rate, font=font(14), fill=color if working[i] else MUTED, anchor="ms")
        # share of the total along the bottom
        total = sum(values)
        by = base + 92 if self.portrait else h - 48
        left, right = 24, w - 24
        d.rounded_rectangle((left, by, right, by + 14), radius=7, fill=PANEL)
        if total:
            cut = left + (right - left) * values[0] / total
            if values[1]:
                d.rounded_rectangle((left, by, right, by + 14), radius=7, fill=MINT)
            if values[0]:
                d.rounded_rectangle((left, by, max(left + 14, cut), by + 14), radius=7, fill=CLAWD_COLOR)
                if values[1] and cut > left + 20:
                    d.rectangle((cut - 7, by, cut, by + 14), fill=CLAWD_COLOR)
            share = values[0] / total * 100
            d.text((left, by + 32), f"{share:.0f}%", font=font(14, "semibold"), fill=CLAWD_COLOR, anchor="ls")
            d.text((right, by + 32), f"{100 - share:.0f}%", font=font(14, "semibold"), fill=MINT, anchor="rs")
            d.text((w / 2, by + 32), f"{fmt_tokens(total)} together", font=font(13), fill=MUTED, anchor="ms")
        return img

    def build_settings(self):
        w, form = panel(self)
        metric = QComboBox()
        for k, label in METRICS.items():
            metric.addItem(label, k)
        metric.setCurrentIndex(max(0, metric.findData(self.cfg["metric"])))
        metric.currentIndexChanged.connect(lambda: self.set("metric", metric.currentData()))
        form.addRow("Compete in:", metric)
        return w
