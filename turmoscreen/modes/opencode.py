"""opencode monitor: tokens, models, speed, tools and value, read from opencode's own database."""
import math
import time
from datetime import datetime

from PIL import ImageDraw
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel, QSpinBox

from ..draw import (BG, BLUE, GREEN, MINT, MUTED, ORANGE, PANEL, PURPLE, TEXT, bar, canvas, draw_bot, ellipsize,
                    fmt_money, fmt_span, fmt_tokens, pretty_model)
from ..fonts import font
from ..opencode import OpenCodeWatcher, fetch_go_limits
from ..usage import LimitsWatcher
from .base import Mode, panel
from .tokens import pct_color, reset_text

VIEWS = {"dashboard": "Dashboard", "models": "Models", "activity": "Activity (hours and tools)",
         "typing": "Robot typing tokens", "limits": "OpenCode Go limits", "rotate": "Rotate through all"}
GOLD = (248, 200, 96)
PARTS = (("Input", "t_in", BLUE), ("Output", "t_out", ORANGE), ("Reasoning", "t_reason", GOLD),
         ("Cache rd", "t_cr", GREEN), ("Cache wr", "t_cw", PURPLE))
OTHER_DAY = (96, 104, 112)
CELL_W, CELL_H = 12, 14  # typing view: one token block


class OpenCodeMode(Mode):
    id = "opencode"
    name = "OpenCode"
    group = "AI"
    tracks_agent = shows_agents = True
    description = ("Everything opencode does, live from its local database: tokens by type, models, speed, tools, "
                   "sessions and what it would cost at public API prices. Message text is never read.")
    DEFAULTS = {"view": "dashboard", "rotate_seconds": 15, "value": True, "titles": False, "limits": False}

    def __init__(self, settings):
        super().__init__(settings)
        self.watcher = OpenCodeWatcher()
        self.watcher.use_prices = bool(self.cfg["value"])
        self.limits = LimitsWatcher(fetch=lambda: fetch_go_limits(self.watcher.store.path))
        self.limits.enabled = bool(self.cfg["limits"])
        self._static = self._sig = None
        self._page = []        # typing view: colours of the blocks typed so far
        self._owed = 0.0
        self._last_t = None

    # ------------------------------------------------------------ agent
    def activate(self):
        self.watch()
        if self.cfg["limits"]:
            self.limits.start()

    def watch(self):
        self.watcher.start()

    def busy(self, now):
        return self.watcher.stats.working

    def take_finished(self):
        return [(sec, "opencode is done" if ok else "opencode ran into an error",
                 " · ".join(filter(None, (folder, fmt_span(sec), f"{fmt_tokens(tokens)} tokens"))),
                 MINT if ok else (248, 88, 72)) for sec, ok, folder, tokens in self.watcher.take_finished()]

    # ------------------------------------------------------------ drawing
    def _view(self, now):
        v = self.cfg["view"]
        if v == "rotate":
            order = [k for k in VIEWS if k != "rotate" and (k != "limits" or self.cfg["limits"])]
            return order[int(now // max(3, int(self.cfg["rotate_seconds"]))) % len(order)]
        return v if v in VIEWS else "dashboard"

    def fps(self):
        return 60.0 if self._view(time.time()) == "typing" and self.watcher.stats.working else 20.0

    def _status(self, s, now):
        if not s.loaded:
            return "Not found"
        if s.working:
            return "Working " + fmt_span(now - s.working_since)
        return "Idle " + fmt_span(now - s.last_time) if s.last_time else "No data"

    def render(self, now):
        s = self.watcher.stats
        view = self._view(now)
        sig = (self.size, view, id(s), self._status(s, now), datetime.fromtimestamp(now).strftime("%H:%M"),
               self.cfg["titles"], self.cfg["limits"], self.limits.status, self.limits.updated)
        if sig != self._sig or self._static is None:
            self._static = getattr(self, "_draw_" + view)(s, now)
            self._sig = sig
        img = self._static.copy()
        d = ImageDraw.Draw(img)
        if view == "typing":
            self._type(d, s, now)
        x, y, unit = self._bot_box(view)
        draw_bot(d, x, y, unit, now, s.working)
        return img

    def _bot_box(self, view):
        w = self.size[0]
        if view == "typing":
            return ((w - 17 * 8) // 2, 24, 8) if self.portrait else (28, 44, 8)
        return (12, 24, 7) if self.portrait else (21, 26, 8)

    def _head(self, s, now):
        """The part every view shares: robot, status, clock. Returns the image and the area left for the view."""
        w, h = self.size
        img, d = canvas(BG, self.size)
        lt = datetime.fromtimestamp(now)
        status = self._status(s, now)
        color = MINT if s.working else MUTED
        where = s.title if self.cfg["titles"] and s.title else s.project
        if self.portrait:
            d.text((144, 40), "opencode", font=font(22, "semibold"), fill=TEXT, anchor="ls")
            d.ellipse((145, 54, 155, 64), fill=color)
            d.text((160, 65), status, font=font(16, "semibold"), fill=TEXT if s.working else MUTED, anchor="ls")
            d.text((143, 104), lt.strftime("%H:%M"), font=font(32, "bold"), fill=TEXT, anchor="ls")
            f = font(14)
            d.text((144, 126), ellipsize(where, f, w - 156), font=f, fill=MUTED, anchor="ls")
            d.line((12, 142, w - 12, 142), fill=PANEL, width=2)
            return img, d, (12, 150, w - 12, h - 8)
        cx = 89
        d.text((cx, 146), "opencode", font=font(22, "semibold"), fill=TEXT, anchor="ms")
        f = font(16, "semibold")
        sx = cx - (d.textlength(status, font=f) + 16) / 2
        d.ellipse((sx, 162, sx + 10, 172), fill=color)
        d.text((sx + 16, 173), status, font=f, fill=TEXT if s.working else MUTED, anchor="ls")
        d.text((cx, 226), lt.strftime("%H:%M"), font=font(40, "bold"), fill=TEXT, anchor="ms")
        d.text((cx, 250), lt.strftime("%a %d %b").replace(" 0", " "), font=font(15), fill=MUTED, anchor="ms")
        f = font(13)
        d.text((cx, 280), ellipsize(where, f, 160), font=f, fill=MUTED, anchor="ms")
        d.text((cx, 302), ellipsize(pretty_model(s.model), f, 160), font=f, fill=MINT, anchor="ms")
        d.line((178, 14, 178, h - 14), fill=PANEL, width=2)
        return img, d, (194, 8, w - 12, h - 6)

    def _draw_dashboard(self, s, now):
        img, d, (x0, y0, x1, y1) = self._head(s, now)
        d.text((x0, y0 + 14), "TODAY", font=font(14, "semibold"), fill=MUTED, anchor="ls")
        d.text((x1, y0 + 14), f"{s.t_msgs:,} replies · {s.prompts} prompts", font=font(13), fill=MUTED, anchor="rs")
        d.text((x0 - 3, y0 + 64), fmt_tokens(s.today), font=font(50, "bold"), fill=TEXT, anchor="ls")
        d.text((x1, y0 + 62), "tokens", font=font(16), fill=MUTED, anchor="rs")
        rows = [(n, getattr(s, k), c) for n, k, c in PARTS if k != "t_cw" or s.t_cw]
        y, step = y0 + 88, 20 if len(rows) > 4 else 22
        for name, v, col in rows:
            d.ellipse((x0, y - 10, x0 + 9, y - 1), fill=col)
            d.text((x0 + 15, y), name, font=font(15), fill=TEXT, anchor="ls")
            bar(d, x0 + 104, y - 9, x1 - x0 - 176, 7, PANEL)
            if v:
                bar(d, x0 + 104, y - 9, max(7, (x1 - x0 - 176) * v / max(1, s.today)), 7, col)
            d.text((x1, y), fmt_tokens(v), font=font(15, "semibold"), fill=TEXT, anchor="rs")
            y += step
        y -= 8
        d.line((x0, y, x1, y), fill=PANEL, width=2)
        cells = [("TOK / MIN", fmt_tokens(s.rate_1m), TEXT), ("TOK / S", f"{s.speed:.0f}" if s.speed else "–", TEXT),
                 ("REPLY IN", f"{s.first_token:.1f}s" if s.first_token else "–", TEXT),
                 ("VALUE", fmt_money(s.value) if s.priced else "–", MINT)]
        cols = 2 if self.portrait else 4
        cw = (x1 - x0) / cols
        for i, (label, value, col) in enumerate(cells):
            cx, cy = x0 + (i % cols) * cw, y + 18 + (i // cols) * 46
            d.text((cx, cy), label, font=font(11, "semibold"), fill=MUTED, anchor="ls")
            d.text((cx - 1, cy + 23), value, font=font(20, "bold"), fill=col, anchor="ls")
        self._bars(d, x0, x1, y + 18 + 46 * (len(cells) // cols) - 12, y1 - 16, s.days, s.day_names, 6)
        return img

    @staticmethod
    def _bars(d, x0, x1, top, base, values, labels, now_i, every=1):
        top_v, slot = max(1, max(values)), (x1 - x0) / len(values)
        bw = min(24, max(3, slot * 0.72))
        for i, v in enumerate(values):
            x = x0 + i * slot + (slot - bw) / 2
            hh = max(3, (base - top) * v / top_v) if v else 2
            d.rectangle((x, base - hh, x + bw, base), fill=MINT if i == now_i else OTHER_DAY)
            if i % every == 0:
                d.text((x + bw / 2, base + 15), labels[i], font=font(12), fill=TEXT if i == now_i else MUTED, anchor="ms")

    def _draw_models(self, s, now):
        img, d, (x0, y0, x1, y1) = self._head(s, now)
        d.text((x0, y0 + 14), "MODELS · " + ("THIS WEEK" if s.models_week else "TODAY"), font=font(14, "semibold"),
               fill=MUTED, anchor="ls")
        total = max(1, sum(m[1] for m in s.models))
        colors = (MINT, BLUE, ORANGE, PURPLE, GOLD, GREEN)
        rows = s.models[:6 if self.portrait else 5]
        if not rows:
            d.text((x0, y0 + 60), "No replies yet", font=font(18, "semibold"), fill=TEXT, anchor="ls")
        step = (y1 - y0 - 24) / max(5, len(rows))
        for i, (name, tokens, value) in enumerate(rows):
            y = y0 + 42 + i * step
            f = font(16, "semibold")
            d.text((x1, y), fmt_tokens(tokens), font=f, fill=TEXT, anchor="rs")
            d.text((x0, y), ellipsize(pretty_model(name), f, x1 - x0 - 70), font=f, fill=TEXT, anchor="ls")
            bar(d, x0, y + 9, x1 - x0, 8, PANEL)
            bar(d, x0, y + 9, max(8, (x1 - x0) * tokens / total), 8, colors[i])
            note = f"{tokens / total * 100:.0f}%" + (f" · {fmt_money(value)}" if value else "")
            d.text((x0, y + 32), note, font=font(12), fill=MUTED, anchor="ls")
        return img

    def _draw_activity(self, s, now):
        img, d, (x0, y0, x1, y1) = self._head(s, now)
        d.text((x0, y0 + 14), "TODAY BY HOUR", font=font(14, "semibold"), fill=MUTED, anchor="ls")
        self._bars(d, x0, x1, y0 + 24, y0 + 92, s.hours, [str(h) for h in range(24)], datetime.fromtimestamp(now).hour, 6)
        y = y0 + 132
        cw = (x1 - x0) / 4
        for i, (label, v) in enumerate((("PROMPTS", s.prompts), ("REPLIES", s.t_msgs), ("SESSIONS", s.sessions),
                                        ("ERRORS", s.failed))):
            d.text((x0 + i * cw, y), label, font=font(11, "semibold"), fill=MUTED, anchor="ls")
            d.text((x0 + i * cw - 1, y + 24), f"{v:,}", font=font(20, "bold"),
                   fill=(248, 88, 72) if label == "ERRORS" and v else TEXT, anchor="ls")
        y += 48
        d.text((x0, y), "TOOLS", font=font(11, "semibold"), fill=MUTED, anchor="ls")
        most = max([c for _, c in s.tools] or [1])
        for i, (name, count) in enumerate(s.tools[:int((y1 - y) // 21)]):
            yy = y + 20 + i * 21
            f = font(14)
            d.text((x0, yy), ellipsize(name, f, 84), font=f, fill=TEXT, anchor="ls")
            bar(d, x0 + 92, yy - 9, max(8, (x1 - x0 - 140) * count / most), 8, MINT if i == 0 else OTHER_DAY)
            d.text((x1, yy), f"{count:,}", font=font(14, "semibold"), fill=TEXT, anchor="rs")
        return img

    def _draw_limits(self, s, now):
        img, d, (x0, y0, x1, y1) = self._head(s, now)
        d.text((x0, y0 + 14), "OPENCODE GO", font=font(14, "semibold"), fill=MUTED, anchor="ls")
        rows = self.limits.limits[:3]
        if not rows:
            text = self.limits.status if self.cfg["limits"] else "Turn on the plan limits in the app to see them here"
            d.text((x0, y0 + 50), "No limits to show", font=font(18, "semibold"), fill=TEXT, anchor="ls")
            f, line, y = font(14), "", y0 + 76
            for word in text.split():
                if line and f.getlength(line + " " + word) > x1 - x0:
                    d.text((x0, y), line, font=f, fill=MUTED, anchor="ls")
                    line, y = "", y + 19
                line = (line + " " + word).strip()
            d.text((x0, y), line, font=f, fill=MUTED, anchor="ls")
        for i, l in enumerate(rows):
            y = y0 + 44 + i * 90
            d.text((x0, y), l.label, font=font(16, "semibold"), fill=TEXT, anchor="ls")
            d.text((x1, y + 4), f"{l.percent:.0f}%", font=font(28, "bold"), fill=pct_color(l.percent), anchor="rs")
            bar(d, x0, y + 14, x1 - x0, 10, PANEL)
            bar(d, x0, y + 14, max(10, (x1 - x0) * min(100, l.percent) / 100), 10, pct_color(l.percent))
            d.text((x0, y + 44), reset_text(l.resets_at, now), font=font(14), fill=MUTED, anchor="ls")
        return img

    # ------------------------------------------------------------ typing view
    def _page_box(self):
        w, h = self.size
        return (16, 214, w - 16, h - 16) if self.portrait else (196, 16, w - 16, h - 16)

    def _draw_typing(self, s, now):
        w, h = self.size
        img, d = canvas(BG, self.size)
        cx, y = (w // 2, 132) if self.portrait else (96, 150)
        f = font(15, "semibold")
        status = self._status(s, now)
        d.text((cx, y), status, font=f, fill=TEXT if s.working else MUTED, anchor="ms")
        d.text((cx, y + 40), fmt_tokens(s.rate_1m), font=font(36, "bold"), fill=MINT if s.rate_1m else MUTED, anchor="ms")
        d.text((cx, y + 60), "tokens / min", font=font(13), fill=MUTED, anchor="ms")
        if not self.portrait:
            for i, t in enumerate((f"{s.speed:.0f} tokens/s" if s.speed else "", f"today {fmt_tokens(s.today)}",
                                   ellipsize(pretty_model(s.model), font(13), 164))):
                d.text((cx, y + 98 + i * 22), t, font=font(13), fill=MUTED, anchor="ms")
        x0, y0, x1, y1 = self._page_box()
        d.rounded_rectangle((x0 - 6, y0 - 6, x1 + 6, y1 + 6), radius=12, fill=BOT_PAGE, outline=PANEL, width=2)
        return img

    def _type(self, d, s, now):
        """One block per batch of tokens, coloured by type, typed line after line like code. A single small block
        changes per frame, which is why this can run at 60 fps."""
        x0, y0, x1, y1 = self._page_box()
        cols, rows = int((x1 - x0) // CELL_W), int((y1 - y0) // CELL_H)
        dt = 0.0 if self._last_t is None else max(0.0, min(0.5, now - self._last_t))
        self._last_t = now
        if s.working:
            self._owed += dt * max(5.0, min(26.0, 6.0 + 5.0 * math.log10(max(1.0, s.rate_1m / 10_000))))
        while self._owed >= 1.0:
            self._owed -= 1.0
            if len(self._page) >= cols * rows:
                del self._page[:cols * max(1, rows // 3)]  # scroll by a third: rare, so it can cost more
            n = len(self._page)
            col, row = n % cols, n // cols
            seed = (row * 7919 + int(now // 60) * 31) % 97
            if col < (seed % 4) * 2 or col > cols - 2 - seed % 9:
                self._page.append(None)                   # indentation and line ends
                self._owed += 1.0 if col else 0.0
                continue
            mix = [(s.mix_1m[0], BLUE), (s.mix_1m[1] * 40, ORANGE), (s.mix_1m[2], PURPLE), (s.mix_1m[3] * 0.2, GREEN)]
            total = sum(m[0] for m in mix) or 1
            pick, acc, color = ((n * 48271 + seed) % 1009) / 1009 * total, 0, MINT
            for v, c in mix:
                acc += v
                if pick <= acc and v:
                    color = c
                    break
            self._page.append(None if (n * 16807 + seed) % 6 == 0 else color)
        for i, c in enumerate(self._page[:cols * rows]):
            if c:
                x, y = x0 + i % cols * CELL_W, y0 + i // cols * CELL_H
                d.rectangle((x, y + 3, x + CELL_W - 3, y + CELL_H - 4), fill=c)
        i = min(len(self._page), cols * rows - 1)
        if int(now * 2) % 2 or s.working:
            x, y = x0 + i % cols * CELL_W, y0 + i // cols * CELL_H
            d.rectangle((x, y + 1, x + 5, y + CELL_H - 2), fill=MINT)

    # ------------------------------------------------------------ settings
    def build_settings(self):
        w, form = panel(self)
        view = QComboBox()
        for k, label in VIEWS.items():
            view.addItem(label, k)
        view.setCurrentIndex(max(0, view.findData(self.cfg["view"])))
        view.currentIndexChanged.connect(lambda: self.set("view", view.currentData()))
        form.addRow("View:", view)
        rotate = QSpinBox()
        rotate.setRange(3, 600)
        rotate.setSuffix(" s")
        rotate.setValue(int(self.cfg["rotate_seconds"]))
        rotate.valueChanged.connect(lambda v: self.set("rotate_seconds", v))
        form.addRow("Rotate every:", rotate)

        value = QCheckBox("Estimate the value at public API prices")
        value.setToolTip("Downloads the public price list from models.dev once a week. Nothing about you is sent.")
        value.setChecked(bool(self.cfg["value"]))

        def set_value(v):
            self.set("value", v)
            self.watcher.use_prices = v
        value.toggled.connect(set_value)
        form.addRow("", value)
        titles = QCheckBox("Show the session's title instead of its folder")
        titles.setChecked(bool(self.cfg["titles"]))
        titles.toggled.connect(lambda v: self.set("titles", v))
        form.addRow("", titles)
        limits = QCheckBox("Show OpenCode Go plan limits")
        limits.setToolTip("Asks opencode.ai for your 5-hour, weekly and monthly usage, with the login opencode keeps on\n"
                          "this computer (or OPENCODE_API_KEY). It is sent only to opencode.ai, never stored or changed.")
        limits.setChecked(bool(self.cfg["limits"]))

        def set_limits(v):
            self.set("limits", v)
            self.limits.enabled = v
            if v:
                self.limits.start()
            self.limits.refresh_now()
        limits.toggled.connect(set_limits)
        form.addRow("", limits)
        status, path = QLabel("…"), QLabel("…")
        path.setWordWrap(True)
        status.setWordWrap(True)
        form.addRow("Status:", status)
        form.addRow("Database:", path)

        def refresh():
            s = self.watcher.stats
            path.setText(str(self.watcher.store.path or "opencode has not been used on this computer yet"))
            text = f"{len(self.watcher.store.entries):,} replies in the last week" if s.loaded else "Waiting for opencode"
            if self.cfg["limits"]:
                text += f" · limits: {self.limits.status}"
            status.setText(text)
        timer = QTimer(w)
        timer.timeout.connect(refresh)
        timer.start(1000)
        refresh()
        return w


BOT_PAGE = (16, 20, 24)
