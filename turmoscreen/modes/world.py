"""Little World: a living diorama. The sky follows the real time of day, the weather follows the processor, the
forest grows with today's tokens, and the two agents walk around while they work."""
import math
import random
from datetime import datetime

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel

from ..draw import blend, draw_bot, draw_clawd, fmt_tokens
from ..fonts import font
from .base import Mode, panel

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

# sky colours (top, bottom) by the sun's height: deep night, dusk/dawn, day
NIGHT, TWILIGHT, DAY = ((6, 8, 26), (26, 30, 66)), ((58, 52, 116), (248, 152, 112)), ((64, 132, 216), (176, 214, 240))
SEASONS = {"auto": "Follow the date (north)", "south": "Follow the date (south)", "spring": "Spring",
           "summer": "Summer", "autumn": "Autumn", "winter": "Winter"}
WEATHERS = {"auto": "Follow the processor load", "clear": "Always clear", "rain": "Always rain", "storm": "Always stormy"}
GROUND = {"spring": (96, 160, 80), "summer": (80, 144, 64), "autumn": (152, 128, 64), "winter": (216, 224, 236)}
SMOKE_EVERY, SMOKE_LIFE = 1.1, 4.4
MAX_TREES = 18


def sun(now):
    """(share of daylight gone, height -1..1, is it day): sunrise and sunset by date, for a middle latitude."""
    t = datetime.fromtimestamp(now)
    hour = t.hour + t.minute / 60
    tilt = math.radians(23.44) * math.sin(2 * math.pi * (284 + t.timetuple().tm_yday) / 365)
    half = math.degrees(math.acos(max(-1, min(1, -math.tan(math.radians(35)) * math.tan(tilt))))) / 15
    rise, fall = 12 - half, 12 + half
    if rise <= hour <= fall:
        share = (hour - rise) / (fall - rise)
        return share, math.sin(math.pi * share), True
    share = ((hour - fall) % 24) / (24 - (fall - rise))
    return share, -math.sin(math.pi * share), False


def moon_phase(now):
    """0 = new, 0.5 = full."""
    return ((now - 947182440) / 86400 / 29.530588853) % 1.0


class WorldMode(Mode):
    id = "world"
    name = "Little World"
    group = "Ambient"
    shows_agents = True
    description = ("A tiny living landscape. The sky follows your real time of day and the moon its real phase, rain and "
                   "storms come with processor load, and the forest grows with today's tokens: orange trees from "
                   "Claude, green ones from opencode. Both come out for a walk while they work.")
    DEFAULTS = {"season": "auto", "weather": "auto", "clock": True}

    def __init__(self, settings):
        super().__init__(settings)
        self._static = self._sig = None
        self._load, self._load_at = None, 0.0
        self._weather = "clear"
        rng = random.Random(11)
        self._stars = [(rng.random(), rng.random() ** 1.3, rng.choice((96, 136, 184, 232))) for _ in range(70)]
        self._drops = [(rng.random(), rng.random(), rng.uniform(0.8, 1.2)) for _ in range(12)]
        self._spots = [rng.random() for _ in range(MAX_TREES * 3)]
        self._clouds = {}
        self._walk = {}

    def activate(self):
        for mode, _, _, _ in self.agents():
            mode.watch()

    def fps(self):
        return 60.0

    # ------------------------------------------------------------ what is going on
    def _season(self, now):
        s = self.cfg["season"]
        if s in GROUND:
            return s
        month = datetime.fromtimestamp(now).month
        if s == "south":
            month = (month + 5) % 12 + 1
        return ("winter", "spring", "summer", "autumn")[month % 12 // 3]

    def _weather_now(self, now):
        w = self.cfg["weather"]
        if w in ("clear", "rain", "storm"):
            return w
        if psutil is not None and not 0 <= now - self._load_at < 2:
            load = psutil.cpu_percent(None)
            self._load = load if self._load is None else self._load * 0.75 + load * 0.25
            self._load_at = now
            up = {"clear": 45, "rain": 80, "storm": 999}[self._weather]
            down = {"clear": -1, "rain": 30, "storm": 65}[self._weather]
            order = ("clear", "rain", "storm")
            i = order.index(self._weather)
            self._weather = order[i + 1] if self._load > up else order[i - 1] if self._load < down else self._weather
        return self._weather

    def _ground_y(self):
        return int(self.size[1] * (0.74 if self.portrait else 0.7))

    # ------------------------------------------------------------ still parts
    def _sky(self, now, weather):
        w, h = self.size
        _, height, _ = sun(now)
        if height < 0:
            a = min(1.0, -height / 0.28)
            top, bottom = (blend(TWILIGHT[i], NIGHT[i], a) for i in (0, 1))
        else:
            a = min(1.0, height / 0.35)
            top, bottom = (blend(TWILIGHT[i], DAY[i], a) for i in (0, 1))
        if weather != "clear":
            grey = sum(top) / 3 * 0.7
            k = 0.55 if weather == "rain" else 0.78
            top, bottom = blend(top, (grey, grey, grey * 1.1), k), blend(bottom, (grey * 1.3, grey * 1.3, grey * 1.4), k)
        a = np.linspace(0, 1, h, dtype=np.float32)[:, None, None] ** 1.2 / (self._ground_y() / h) ** 1.2
        a = np.clip(a, 0, 1)
        sky = np.array(top, np.float32) * (1 - a) + np.array(bottom, np.float32) * a
        return Image.fromarray(np.broadcast_to(sky, (h, w, 3)).astype(np.uint8)), top, bottom

    def _draw_still(self, now, season, weather, trees):
        w, h = self.size
        gy = self._ground_y()
        share, height, day = sun(now)
        img, top, bottom = self._sky(now, weather)
        d = ImageDraw.Draw(img)
        light = max(0.28, min(1.0, 0.45 + height * 1.6)) * (0.8 if weather == "storm" else 1.0)
        shade = lambda c: tuple(int(v * light) for v in c)  # noqa: E731
        if height < 0.05 and weather == "clear":
            for x, y, v in self._stars:
                v = int(v * min(1.0, max(0.0, 0.3 - height * 3)))
                d.point((x * w, y * gy * 0.9), fill=(max(v, top[0]), max(v, top[1]), max(v, top[2])))
        if weather == "clear":
            cx, cy = w * (0.08 + 0.84 * share), gy - 20 - abs(height) * (gy - 62)
            if day:
                for r, k in ((30, 0.12), (24, 0.25)):
                    here = img.getpixel((int(min(w - 1, max(0, cx))), int(max(0, cy))))
                    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=blend(here, (255, 236, 170), k))
                d.ellipse((cx - 17, cy - 17, cx + 17, cy + 17), fill=(255, 228, 136))
            else:
                self._moon(img, cx, cy, 15, moon_phase(now))
        # two rows of hills, the far one hazier
        far, near = blend(shade((96, 120, 136)), bottom, 0.45), shade(blend(GROUND[season], (56, 88, 88), 0.55))
        for color, amp, base, f, ph in ((far, 34, 40, 2.3, 0.6), (near, 20, 14, 3.4, 2.1)):
            ridge = [gy - base - amp * (0.5 + 0.5 * math.sin(x / w * f * math.pi + ph)) * (0.8 + 0.2 * math.sin(x * 0.05))
                     for x in range(0, w + 5, 4)]
            pts = list(zip(range(0, w + 5, 4), ridge))
            d.polygon(pts + [(w, gy + 2), (0, gy + 2)], fill=color)
            if season == "winter" and color is far:
                peak = min(ridge) + 9
                for a, b in zip(pts, pts[1:]):
                    if a[1] < peak and b[1] < peak:
                        d.line((*a, *b), fill=shade((232, 238, 246)), width=4)
        ground = shade(GROUND[season])
        d.rectangle((0, gy, w, h), fill=ground)
        d.rectangle((0, gy, w, gy + 2), fill=blend(ground, (255, 255, 255), 0.18))
        path = shade((176, 152, 112) if season != "winter" else (188, 196, 212))
        d.rectangle((0, h - 34, w, h - 12), fill=path)
        for x in range(8, w, 38):
            d.rectangle((x, h - 25 + (x * 7) % 9, x + 5, h - 23 + (x * 7) % 9), fill=blend(path, (0, 0, 0), 0.14))
        self._forest(d, trees, season, shade, gy)
        self._house(d, day and height > 0.12 and weather != "storm", shade, gy, season)
        if self.cfg["clock"]:
            text = datetime.fromtimestamp(now).strftime("%H:%M")
            f = font(34, "bold")
            d.text((17, 43), text, font=f, fill=blend(top, (0, 0, 0), 0.45), anchor="ls")
            d.text((16, 42), text, font=f, fill=(248, 248, 248), anchor="ls")
        return img

    @staticmethod
    def _moon(img, cx, cy, r, phase):
        """The moon as it looks tonight, lit from the right side."""
        ss = 4
        n = 2 * r * ss
        yy, xx = np.mgrid[0:n, 0:n]
        x, y = (xx + 0.5) / (r * ss) - 1, (yy + 0.5) / (r * ss) - 1
        disc = x * x + y * y <= 1
        edge = np.sqrt(np.clip(1 - y * y, 0, 1)) * math.cos(2 * math.pi * phase)
        lit = disc & ((x > edge) if phase <= 0.5 else (x < -edge))
        a = Image.fromarray((lit * 255).astype(np.uint8)).resize((2 * r, 2 * r), Image.LANCZOS)
        dim = Image.fromarray((disc * 26).astype(np.uint8)).resize((2 * r, 2 * r), Image.LANCZOS)
        at = (int(cx) - r, int(cy) - r)
        img.paste((200, 208, 228), at, dim)
        img.paste((244, 240, 220), at, a)

    def _forest(self, d, trees, season, shade, gy):
        w, h = self.size
        spots = sorted(range(len(trees)), key=lambda i: self._spots[i * 2 + 1])
        for i in spots:  # back to front
            depth = self._spots[i * 2 + 1]
            x, y = 14 + self._spots[i * 2] * (w * 0.64), gy + 4 + depth * (h - gy - 46)
            s = 0.75 + depth * 0.5
            color = trees[i]
            d.rectangle((x - 2 * s, y - 8 * s, x + 2 * s, y), fill=shade((104, 72, 48)))
            for k, (ww, yy) in enumerate(((13, 8), (11, 18), (8, 28))):
                leaf = shade(blend(color, (255, 255, 255), 0.1 * k))
                d.polygon([(x - ww * s, y - yy * s), (x + ww * s, y - yy * s), (x, y - (yy + 16) * s)], fill=leaf)
                if season == "winter":
                    d.polygon([(x - ww * 0.42 * s, y - (yy + 9) * s), (x + ww * 0.42 * s, y - (yy + 9) * s),
                               (x, y - (yy + 16) * s)], fill=shade((240, 244, 250)))

    def _house_at(self):
        return int(self.size[0] * (0.76 if not self.portrait else 0.7)), self._ground_y() + 26

    def _house(self, d, bright, shade, gy, season):
        x, y = self._house_at()
        wall, roof = shade((232, 216, 188)), shade((168, 72, 64))
        d.rectangle((x + 48, y - 74, x + 58, y - 48), fill=shade((136, 96, 88)))
        d.rectangle((x, y - 40, x + 72, y), fill=wall)
        d.polygon([(x - 8, y - 40), (x + 80, y - 40), (x + 58, y - 66), (x + 14, y - 66)], fill=roof)
        if season == "winter":
            d.polygon([(x + 8, y - 60), (x + 64, y - 60), (x + 58, y - 67), (x + 14, y - 67)], fill=shade((240, 244, 250)))
        d.rectangle((x + 30, y - 26, x + 44, y), fill=shade((112, 72, 56)))
        glass = shade((152, 192, 216)) if bright else (255, 212, 112)
        for wx in (x + 8, x + 52):
            d.rectangle((wx, y - 30, wx + 13, y - 16), fill=glass)
            d.line((wx + 6, y - 30, wx + 6, y - 16), fill=wall, width=1)

    # ------------------------------------------------------------ moving parts
    def _cloud(self, i, dark):
        key = (i, dark)
        if key not in self._clouds:
            rng = random.Random(i)
            w, h, ss = 84 + i * 14, 34, 3
            m = Image.new("L", (w * ss, h * ss), 0)
            d = ImageDraw.Draw(m)
            d.rounded_rectangle((4 * ss, 18 * ss, (w - 4) * ss, 30 * ss), radius=6 * ss, fill=255)
            for k in range(5):
                r = rng.uniform(8, 13)
                cx = 16 + k * (w - 32) / 4
                d.ellipse(((cx - r) * ss, (20 - r) * ss, (cx + r) * ss, (20 + r) * ss), fill=255)
            m = m.filter(ImageFilter.GaussianBlur(ss)).resize((w, h), Image.LANCZOS)
            self._clouds[key] = m
        return self._clouds[key]

    def render(self, now):
        w, h = self.size
        season, weather = self._season(now), self._weather_now(now)
        agents = self.agents()
        trees = self._trees([s.today for _, s, _, _ in agents])
        # The sky moves on in steps of 3 minutes: recolouring all of it costs a second of the link.
        sig = (self.size, int(now // 180), datetime.fromtimestamp(now).minute if self.cfg["clock"] else 0, season,
               weather, len(trees), self.cfg["clock"])
        if sig != self._sig:
            self._static, self._sig = self._draw_still(now // 180 * 180 if not self.cfg["clock"] else now, season,
                                                       weather, trees), sig
        img = self._static.copy()
        d = ImageDraw.Draw(img)
        gy = self._ground_y()
        _, height, day = sun(now)

        light = max(0.3, min(1.0, 0.55 + height))
        for i in range(1 if weather == "clear" else 3):
            mask = self._cloud(i, weather != "clear")
            tone = (248, 248, 252) if weather == "clear" else (152, 156, 168) if weather == "rain" else (92, 96, 108)
            x = int((now * (3 + i * 1.3) + i * w * 0.41) % (w + mask.width) - mask.width)
            img.paste(tuple(int(v * light) for v in tone), (x, 52 + i * 22 + (i % 2) * 8), mask)

        # smoke from the chimney: more and faster with load
        hx, hy = self._house_at()
        for k in range(int(SMOKE_LIFE / SMOKE_EVERY) + 1):
            # each puff moves 12 times a second, at another moment than its neighbours
            age = int((now % SMOKE_EVERY + k * SMOKE_EVERY) * 12 + k / 4) / 12
            if age < SMOKE_LIFE:
                r = 3 + age * 1.6
                x, y = hx + 53 + math.sin(age * 1.4 + k) * 4 + age * 3, hy - 78 - age * 11
                here = img.getpixel((int(min(w - 1, max(0, x))), int(max(0, y))))
                d.ellipse((x - r, y - r, x + r, y + r), fill=blend(here, (224, 224, 228), 0.5 * (1 - age / SMOKE_LIFE)))

        if height < -0.05 and weather == "clear":  # a few stars twinkle
            for i in (3, 17, 31, 44):
                x, y, _ = self._stars[i]
                v = int(150 + 100 * math.sin(now * 2.2 + i))
                d.rectangle((x * w, y * gy * 0.6, x * w + 1, y * gy * 0.6 + 1), fill=(v, v, min(255, v + 12)))

        self._agents(d, now, agents)
        if weather != "clear":
            snow = season == "winter"
            tick = int(now * 60)
            for i, (x, y, v) in enumerate(self._drops[:8 if weather == "rain" else 12]):
                # drops take turns, a third of them per frame, so that every frame arrives complete
                t = (tick - (tick + i) % 3) / 60
                p = (y + t * (0.16 if snow else 0.8) * v) % 1.0
                if snow:
                    px, py = x * w + math.sin(now * 1.5 + y * 9) * 8, p * h
                    d.ellipse((px - 2, py - 2, px + 2, py + 2), fill=(240, 244, 252))
                else:
                    px, py = x * w - p * 24, p * h
                    d.line((px, py, px - 3, py + 11), fill=(152, 184, 224), width=2)
            if weather == "storm" and not snow and now % 7.3 < 0.18:
                self._bolt(d, int(now // 7.3), gy)
        return img

    def _bolt(self, d, seed, gy):
        rng = random.Random(seed)
        x, y = rng.uniform(0.15, 0.6) * self.size[0], 96
        pts = [(x, y)]
        while y < gy - 24:
            x, y = x + rng.uniform(-16, 16), y + rng.uniform(14, 26)
            pts.append((x, y))
        d.line(pts, fill=(255, 248, 200), width=3)

    def _trees(self, tokens):
        """One colour per tree: more tokens, more trees, shared by who used them."""
        total = sum(tokens)
        if not total:
            return [(88, 128, 88)] * 3
        n = max(3, min(MAX_TREES, int((total / 1e6) ** 0.5 * 0.8) + 1))
        claude = round(n * tokens[0] / total)
        if tokens[0] and tokens[1]:
            claude = max(1, min(n - 1, claude))
        colors = [(224, 128, 72)] * claude + [(48, 152, 112)] * (n - claude)
        random.Random(5).shuffle(colors)
        return colors

    def _agents(self, d, now, agents):
        """At work they stroll along the path; off duty they stand by the house."""
        w, h = self.size
        unit = 3
        width = 17 * unit
        lift = 30  # off duty they step up from the path to the grass, out of the way of the other one
        order = sorted(range(len(agents)), key=lambda i: agents[i][1].active(now))
        for i in order:
            working = agents[i][1].active(now)
            st = self._walk.setdefault((i, w), [w * 0.62 + i * (width + 10), -1.0, now, 0.0 if working else lift])
            dt, st[2] = max(0.0, min(0.1, now - st[2])), now
            home = w * 0.62 + i * (width + 10)
            if working:
                st[0] += st[1] * dt * (24 + i * 7)
                if st[0] < 8 or st[0] > w - width - 8:
                    st[1] = 1.0 if st[0] < 8 else -1.0
                    st[0] = max(8, min(w - width - 8, st[0]))
            elif abs(home - st[0]) > 1:
                st[0] += math.copysign(min(abs(home - st[0]), dt * 30), home - st[0])
            up = 0.0 if working else lift
            st[3] += max(-dt * 24, min(dt * 24, up - st[3]))
            moving = working or abs(home - st[0]) > 1 or st[3] < up
            x, y = round(st[0]), h - 14 - 10 * unit - round(st[3])
            if i == 0:
                draw_clawd(d, x, y, unit, now, moving, (24, 24, 24))
            else:
                draw_bot(d, x, y, unit, now, moving)
            if not moving:  # asleep
                phase = (now * 0.5 + i * 0.5) % 1.0
                d.text((x + width * 0.75 + phase * 7, y - 2 - phase * 13), "z", font=font(13, "bold"), fill=(248, 248, 248),
                       anchor="ls")

    def build_settings(self):
        w, form = panel(self)
        for key, label, options in (("season", "Season:", SEASONS), ("weather", "Weather:", WEATHERS)):
            box = QComboBox()
            for k, text in options.items():
                box.addItem(text, k)
            box.setCurrentIndex(max(0, box.findData(self.cfg[key])))
            box.currentIndexChanged.connect(lambda _, b=box, k=key: self.set(k, b.currentData()))
            form.addRow(label, box)
        clock = QCheckBox("Show the time")
        clock.setChecked(bool(self.cfg["clock"]))
        clock.toggled.connect(lambda v: self.set("clock", v))
        form.addRow("", clock)
        legend = QLabel(" · ".join(f"{name}: {fmt_tokens(s.today)} today" for _, s, name, _ in self.agents()))
        legend.setObjectName("hint")
        form.addRow("Forest:", legend)
        return w

