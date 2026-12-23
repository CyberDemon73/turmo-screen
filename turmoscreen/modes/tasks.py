"""Tasks: Mission Control. The current task is a rocket on the pad; finish it and it launches, and becomes a star in
the constellation of the day. Also a star map by due date, a board and a plain list. Edited in task_manager.py."""
import math
import random
import sys
import time
import zlib
from datetime import datetime

from PIL import Image, ImageDraw

from ..draw import blend, draw_mono, ellipsize, fmt_clock
from ..fonts import font
from ..taskbook import PRIORITIES, TaskBook, due_text, due_ts, level_of, rank_of
from .base import Mode
from .timer import Notifier

ACCENTS = {
    "blue": (10, 132, 255), "orange": (255, 159, 10), "red": (255, 69, 58),
    "green": (48, 209, 88), "purple": (191, 90, 242), "pink": (255, 55, 95),
}
THEMES = {
    "dark": dict(bg=(24, 28, 32), text=(255, 255, 255), muted=(142, 142, 147), sep=(56, 56, 56), ring=(99, 99, 102),
                 card=(40, 44, 48)),
    "light": dict(bg=(248, 252, 248), text=(0, 0, 0), muted=(112, 112, 120), sep=(232, 228, 232), ring=(199, 199, 204),
                  card=(232, 236, 232)),
}
VIEWS = {"mission": "Mission Control", "map": "Star map (by due date)", "board": "Board", "list": "List",
         "rotate": "Rotate through all"}
PRIORITY_COLORS = ((112, 120, 144), (96, 168, 240), (248, 184, 64), (248, 88, 72))
LATE, GOLD = (248, 88, 72), (248, 200, 96)
KEY = "Cmd+K" if sys.platform == "darwin" else "Ctrl+K"
SPACE, WHITE, DIM, FAINT = (8, 12, 32), (240, 244, 248), (144, 152, 184), (40, 48, 80)
TAG_COLORS = ((104, 176, 248), (248, 144, 96), (120, 216, 152), (216, 144, 248), (248, 200, 96), (248, 120, 168),
              (96, 216, 216), (176, 184, 248))
SS = 2
LAUNCH, IGNITE, FLY = 3.4, 0.6, 2.1   # seconds: everything, until take-off, in flight
# Real star patterns, as (name, stars, lines between them)
CONSTELLATIONS = (
    ("Big Dipper", ((.02, .22), (.2, .12), (.36, .24), (.52, .38), (.6, .72), (.92, .78), (.98, .4)),
     ((0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 3))),
    ("Cassiopeia", ((.02, .3), (.26, .78), (.5, .42), (.74, .88), (.98, .2)), ((0, 1), (1, 2), (2, 3), (3, 4))),
    ("Orion", ((.26, .06), (.72, .12), (.4, .54), (.5, .5), (.6, .46), (.3, .94), (.8, .9)),
     ((0, 2), (2, 3), (3, 4), (4, 1), (2, 5), (4, 6), (0, 1))),
    ("Cygnus", ((.5, .02), (.47, .34), (.1, .2), (.9, .46), (.4, .98)), ((0, 1), (1, 4), (2, 1), (1, 3))),
)


def tag_color(tag):
    return TAG_COLORS[zlib.crc32(tag.lower().encode()) % len(TAG_COLORS)]


def task_color(t, plain=PRIORITY_COLORS[0]):
    return tag_color(t["tag"]) if t["tag"] else PRIORITY_COLORS[t["priority"]] if t["priority"] else plain


def wrap(text, f, width, lines):
    """`text` in at most `lines` lines that fit `width`; the last one is cut if needed."""
    out, line = [], ""
    for word in text.split():
        test = (line + " " + word).strip()
        if line and f.getlength(test) > width:
            out.append(line)
            line = word
        else:
            line = test
    out.append(line)
    if len(out) > lines:
        out = out[:lines - 1] + [" ".join(out[lines - 1:])]
    return [ellipsize(x, f, width) for x in out]


def rocket(color, fuel, scale=4):
    """The rocket, 34x76, as an RGBA picture; the stripe in its body shows how far the task is (0..1)."""
    w, h, k = 34, 76, scale
    im = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    def poly(pts, fill):
        d.polygon([(x * k, y * k) for x, y in pts], fill=fill)
    dark = blend(color, (0, 0, 0), 0.3)
    poly([(9, 46), (0, 64), (0, 72), (9, 66)], dark)
    poly([(25, 46), (34, 64), (34, 72), (25, 66)], dark)
    d.rectangle((13 * k, 66 * k, 21 * k, 73 * k), fill=(96, 104, 120))
    d.ellipse((8 * k, 0, 26 * k, 60 * k), fill=color)
    d.rectangle((8 * k, 26 * k, 26 * k, 67 * k), fill=(224, 228, 240))
    poly([(8.6, 21), (25.4, 21), (26, 27), (8, 27)], (224, 228, 240))
    d.ellipse((11.5 * k, 27 * k, 22.5 * k, 38 * k), fill=(96, 104, 120))
    d.ellipse((13 * k, 28.5 * k, 21 * k, 36.5 * k), fill=(120, 200, 240))
    d.rounded_rectangle((14 * k, 42 * k, 20 * k, 63 * k), radius=3 * k, fill=(160, 168, 184))
    if fuel > 0:
        d.rounded_rectangle((14 * k, (63 - 21 * max(0.29, min(1.0, fuel))) * k, 20 * k, 63 * k), radius=3 * k, fill=color)
    return im.resize((w, h), Image.LANCZOS)


class TasksMode(Mode):
    id = "tasks"
    name = "Tasks"
    group = "Work"
    panel_share = 0.62
    description = ("Mission Control for your to-dos. The current task stands on the launch pad; finish it and it takes "
                   "off and becomes a star in today's constellation.")
    DEFAULTS = {"title": "Today", "tasks": [], "accent": "blue", "theme": "dark", "show_done": True, "view": "mission",
                "rotate_seconds": 20, "sort": "smart", "history": {}, "xp": 0, "remind": True, "lead": 10, "beep": True}

    def __init__(self, settings):
        super().__init__(settings)
        self.book = TaskBook(self.cfg, self.set)
        self.notifier = Notifier()
        self.focus_entry = None      # set by the manager: puts the cursor in its entry box
        self._key = self._img = None
        self._launch = None          # (task, points, started) on its way up
        self._queue = []
        self._landed = 0.0
        self._timer_y = None
        self._rockets, self._planets = {}, {}
        rng = random.Random(9)
        self._sky = [(rng.random(), rng.random(), rng.choice((64, 96, 136, 176))) for _ in range(46)]

    # ------------------------------------------------------------ outside the picture
    def fps(self):
        v = self._view(time.time())
        return 60.0 if v in ("mission", "map") else 2.0

    def take_notices(self, now):
        accent = ACCENTS.get(self.cfg["accent"], ACCENTS["blue"])
        out = []
        for kind, title, text in self.book.tick(now, int(self.cfg["lead"]), bool(self.cfg["remind"])):
            out.append((title, text, {"due": (248, 184, 64), "rank": GOLD}.get(kind, accent)))
            if kind != "rank":
                self.notifier.finished.emit(f"{title}: {text}")
        return out

    def shutdown(self):
        self.book.stop()

    def capture(self, text):
        """The command palette's "+ something": (what it will do, function)."""
        from ..taskbook import describe, parse_entry
        fields = parse_entry(text)
        return (f"Add task {describe(fields)}", lambda: self.book.add(text)) if fields else None

    def commands(self, go):
        def new():
            go(self.id)
            if self.focus_entry:
                self.focus_entry()
        out = [("New task…", "add todo mission", new)]
        todo = self.book.open()
        if self.book.active is not None:
            out.append(("Stop the task timer", "pause mission", self.book.stop))
        elif todo:
            out.append((f"Start the timer: {todo[0]['text']}", "task focus mission", lambda t=todo[0]["id"]: self.book.start(t)))
        seen = set()
        for t in todo[:30]:
            if t["text"] not in seen:
                seen.add(t["text"])
                out.append((f"Finish: {t['text']}", "task done complete tick " + t["tag"], lambda i=t["id"]: self.book.complete(i)))
        return out

    # ------------------------------------------------------------ render
    def _view(self, now):
        v = self.cfg["view"]
        if v == "rotate":
            order = [k for k in VIEWS if k != "rotate"]
            return order[int(now // max(5, int(self.cfg["rotate_seconds"]))) % len(order)]
        return v if v in VIEWS else "mission"

    def render(self, now):
        view = self._view(now)
        self._queue += [x for x in self.book.take_launches() if now - x[2] < 15]
        if view != "mission":
            self._launch, self._queue = None, []
        elif self._launch is None and self._queue:
            t, xp, _ = self._queue.pop(0)
            self._launch = (t, xp, now)
        if self._launch and not 0 <= now - self._launch[2] < LAUNCH:
            self._launch, self._landed = None, now
        key = (self.book.rev, self.book.active, view, int(now // 60), self.size, self.cfg["title"], self.cfg["accent"],
               self.cfg["theme"], self.cfg["show_done"], self.cfg["sort"])
        # During a launch the old picture stays: its text would compete with the rocket for the link.
        if key != self._key and (self._launch is None or self._img is None or self._key[4] != self.size):
            self._img, self._key = getattr(self, "_draw_" + view)(now), key
        if view == "mission":
            return self._live_mission(now)
        if view == "map":
            return self._live_map(now)
        return self._img

    def _open(self, now):
        return self.book.open(self.cfg["sort"] != "manual", now)

    def _space(self):
        w, h = self.size
        img = Image.new("RGB", (w * SS, h * SS), SPACE)
        d = ImageDraw.Draw(img)
        for x, y, v in self._sky:
            d.rectangle((x * w * SS, y * h * SS, x * w * SS + 1, y * h * SS + 1), fill=(v, v, min(255, v + 24)))
        return img, d

    # ------------------------------------------------------------ mission control
    def _pad(self):
        """(middle, ground) of the launch pad, and the box of the constellation."""
        return (240, 456, (22, 352, 148, 430)) if self.portrait else (396, 284, (330, 18, 462, 96))

    @staticmethod
    def _stars(n, now):
        """Today's constellation for n finished tasks: (name, stars, lines, how many are lit)."""
        i = datetime.fromtimestamp(now).timetuple().tm_yday
        while n > len(CONSTELLATIONS[i % len(CONSTELLATIONS)][1]):
            n -= len(CONSTELLATIONS[i % len(CONSTELLATIONS)][1])
            i += 1
        return (*CONSTELLATIONS[i % len(CONSTELLATIONS)], n)

    def _draw_mission(self, now):
        w, h = self.size
        S = SS
        img, d = self._space()
        accent = ACCENTS.get(self.cfg["accent"], ACCENTS["blue"])
        todo = self._open(now)
        cx, ground, (sx0, sy0, sx1, sy1) = self._pad()

        def text(x, y, s, size, color, weight="regular", anchor="ls"):
            d.text((x * S, y * S), s, font=font(size * S, weight), fill=color, anchor=anchor)

        # ground, tower and the constellation of the day
        d.ellipse(((cx - 108) * S, ground * S, (cx + 108) * S, (ground + 90) * S), fill=(48, 56, 88))
        d.rectangle(((cx - 24) * S, (ground - 1) * S, (cx + 24) * S, (ground + 4) * S), fill=(96, 104, 136))
        tx = cx + 32
        for y in range(ground - 72, ground, 12):
            d.line((tx * S, y * S, (tx + 8) * S, (y + 12) * S), fill=(80, 88, 120), width=S)
            d.line(((tx + 8) * S, y * S, tx * S, (y + 12) * S), fill=(80, 88, 120), width=S)
        for x in (tx, tx + 8):
            d.line((x * S, (ground - 74) * S, x * S, ground * S), fill=(96, 104, 136), width=S)
        n = self.book.count_today(now)
        name, stars, lines, lit = self._stars(n, now)
        pts = [((sx0 + x * (sx1 - sx0)) * S, (sy0 + y * (sy1 - sy0)) * S) for x, y in stars]
        for a, b in lines:
            on = max(a, b) < lit
            d.line((*pts[a], *pts[b]), fill=(112, 128, 184) if on else FAINT, width=S)
        for i, (x, y) in enumerate(pts):
            r = (3.6 if i < lit else 1.6) * S
            d.ellipse((x - r, y - r, x + r, y + r), fill=GOLD if i < lit else (72, 80, 120))
        text((sx0 + sx1) / 2, sy1 + 20, f"{name}  {lit}/{len(stars)}", 12, DIM, anchor="ms")

        # rank, points and streak
        level, share, _ = level_of(self.cfg["xp"])
        label = f"{rank_of(level).upper()} · LEVEL {level}"
        text(18, 27, label, 12, accent, "semibold")
        d.rounded_rectangle((18 * S, 34 * S, 138 * S, 38 * S), radius=2 * S, fill=FAINT)
        if share > 0:
            d.rounded_rectangle((18 * S, 34 * S, (18 + max(4, 120 * share)) * S, 38 * S), radius=2 * S, fill=accent)
        streak = self.book.streak(now)
        if streak:
            fx = max(158, 18 + font(12, "semibold").getlength(label) + 18)
            d.polygon([(x * S, y * S) for x, y in ((fx + 5, 18), (fx + 10, 28), (fx + 8, 35), (fx + 2, 35), (fx, 28), (fx + 3, 25))],
                      fill=(248, 144, 48))
            text(fx + 15, 34, f"{streak} day" + ("s" if streak > 1 else ""), 13, DIM)

        width = (w - 36) if self.portrait else 286
        if not todo:
            none = not self.book.tasks and not n
            text(18, 104, "No missions yet" if none else "All clear", 32, WHITE, "bold")
            for i, line in enumerate(wrap(f"Add one in the app, or press {KEY} and type  + call mom tomorrow 5pm" if none else
                                          f"{n} mission{'s' if n != 1 else ''} completed today. Enjoy the view.",
                                          font(16), width, 4)):
                text(18, 134 + i * 22, line, 16, DIM)
            if not none:  # a flag on the empty pad
                d.line((cx * S, (ground - 40) * S, cx * S, ground * S), fill=WHITE, width=2 * S)
                d.polygon([(cx * S, (ground - 40) * S), ((cx + 24) * S, (ground - 32) * S), (cx * S, (ground - 24) * S)], fill=accent)
            return img.resize((w, h), Image.LANCZOS)

        t = todo[0]
        size, lines_ = 28, wrap(t["text"], font(28 * S, "bold"), width * S, 9)
        if len(lines_) > 2:
            size, lines_ = 22, wrap(t["text"], font(22 * S, "bold"), width * S, 3)
        y = 50 + size
        for line in lines_:
            text(18, y, line, size, WHITE, "bold")
            y += size + 5
        y += 3
        # chips: due, priority, tag
        due, late = due_text(t, now)
        chips = [(due, LATE if late else (72, 96, 160))] if due else []
        if t["priority"]:
            chips.append((PRIORITIES[t["priority"]], blend(PRIORITY_COLORS[t["priority"]], SPACE, 0.45)))
        if t["tag"]:
            chips.append(("#" + t["tag"], blend(tag_color(t["tag"]), SPACE, 0.55)))
        x, f = 18, font(13 * S, "semibold")
        for label, color in chips:
            label = ellipsize(label, f, 130 * S)
            tw = f.getlength(label) / S
            if x + tw + 16 > 18 + width:
                break
            d.rounded_rectangle((x * S, (y - 13) * S, (x + tw + 16) * S, (y + 7) * S), radius=10 * S, fill=color)
            d.text(((x + 8) * S, (y + 2) * S), label, font=f, fill=WHITE, anchor="ls")
            x += tw + 24
        if chips:
            y += 28
        limit = 236 if self.portrait else 198
        if t["steps"] and y <= limit:
            done = sum(s["done"] for s in t["steps"])
            k = min(12, len(t["steps"]))
            sw = min(24, (width - 60) / k)
            for i in range(k):
                d.rounded_rectangle(((18 + i * sw) * S, (y - 8) * S, (18 + i * sw + sw - 4) * S, (y - 3) * S), radius=2 * S,
                                    fill=accent if i < done * k / len(t["steps"]) else FAINT)
            text(18 + k * sw + 4, y - 1, f"{done}/{len(t['steps'])}", 12, DIM)
            step = next((s["text"] for s in t["steps"] if not s["done"]), None)
            if step and y + 18 <= limit + 6:
                text(18, y + 17, ellipsize("Next: " + step, font(14), width), 14, DIM)
                y += 20
            y += 18
        self._timer_y = 158 if not self.portrait else y + 10 if y + 10 <= limit + 14 else None  # landscape: over the rocket

        # what follows
        top = 262 if self.portrait else 224
        rows = todo[1:4]
        if rows:
            text(18, top, "UP NEXT", 11, DIM, "semibold")
            if len(todo) > 4:
                text(18 + width, top, f"+{len(todo) - 4} more", 11, DIM, anchor="rs")
        for i, r in enumerate(rows):
            y = top + 24 + i * 25
            c = task_color(r)
            d.ellipse((18 * S, (y - 10) * S, 26 * S, (y - 2) * S), fill=c)
            due, late = due_text(r, now)
            f = font(13)
            text(18 + width, y, due, 13, LATE if late else DIM, anchor="rs")
            text(33, y, ellipsize(r["text"], font(15), width - 25 - (f.getlength(due) if due else 0)), 15, WHITE)
        return img.resize((w, h), Image.LANCZOS)

    def _rocket(self, t, fuel):
        color = task_color(t, ACCENTS.get(self.cfg["accent"], ACCENTS["blue"]))
        key = (color, round(fuel * 10))
        if key not in self._rockets:
            self._rockets[key] = rocket(color, key[1] / 10)
        return self._rockets[key]

    def _fuel(self, t, now):
        """How far along a task is: by its steps, else by the time planned for it."""
        if t["steps"]:
            return sum(s["done"] for s in t["steps"]) / len(t["steps"])
        return min(1.0, self.book.spent(t, now) / (t["estimate"] * 60)) if t["estimate"] else 0.0

    def _live_mission(self, now):
        img = self._img.copy()
        d = ImageDraw.Draw(img)
        cx, ground, box = self._pad()
        # a few stars twinkle, away from the text and in steps the link does not feel
        for i, (x, y) in enumerate(((165, 345), (306, 350), (168, 424)) if self.portrait else ((314, 62), (470, 134), (322, 152))):
            v = int(140 + 100 * math.sin(int(now * 6) / 6 * 1.7 + i * 2))
            d.rectangle((x, y, x + 1, y + 1), fill=(v, v, min(255, v + 16)))
        if now % 1.6 < 0.5:
            d.ellipse((cx + 33, ground - 82, cx + 39, ground - 76), fill=LATE)

        if self._launch:
            t, xp, start = self._launch
            self._fly(img, d, t, xp, now - start, cx, ground)
            return img
        todo = self._open(now)
        if not todo:
            return img
        t = todo[0]
        active = t["id"] == self.book.active
        since = now - self._landed
        rise = max(0.0, 1 - since / 0.7) ** 2 * 84  # the next rocket comes up out of the pad
        sprite = self._rocket(t, self._fuel(t, now))
        if rise > 0.5:
            sprite = sprite.crop((0, 0, 34, max(1, int(76 - rise))))
        img.paste(sprite, (cx - 17, int(ground - 76 + rise)), sprite)
        if active:  # engines warm while the timer runs
            r = 3 + int(now * 12) % 3
            d.ellipse((cx - r, ground - 5, cx + r, ground + 1 + r), fill=(248, 184, 64))
        if since < 1.0 and self.book.count_today(now):  # the new star flares up
            _, stars, _, lit = self._stars(self.book.count_today(now), now)
            x, y = stars[lit - 1]
            x, y, r = box[0] + x * (box[2] - box[0]), box[1] + y * (box[3] - box[1]), 4 + since * 12
            d.ellipse((x - r, y - r, x + r, y + r), outline=blend(GOLD, SPACE, since), width=2)
        if self._timer_y and (active or t["spent"] >= 1):
            spent = self.book.spent(t, now)
            f = font(24, "bold")
            txt = fmt_clock(spent)
            note = f"of {t['estimate']} min" if t["estimate"] else "working" if active else "paused"
            if t["estimate"] and spent > t["estimate"] * 60:
                note = f"{(spent - t['estimate'] * 60) / 60:.0f} min over"
            color = WHITE if active else DIM
            if self.portrait:
                draw_mono(d, (18, self._timer_y + 8), txt, f, color, anchor="ls")
                d.text((28 + f.getlength("0" * len(txt)), self._timer_y + 8), note, font=font(14), fill=DIM, anchor="ls")
            else:
                draw_mono(d, (cx, self._timer_y), txt, f, color, anchor="ms")
                d.text((cx, self._timer_y + 18), note, font=font(13), fill=DIM, anchor="ms")
        elif self._timer_y and t["estimate"]:
            at, anchor = ((18, self._timer_y + 4), "ls") if self.portrait else ((cx, self._timer_y + 18), "ms")
            d.text(at, f"about {t['estimate']} min", font=font(13), fill=DIM, anchor=anchor)
        return img

    def _fly(self, img, d, t, xp, s, cx, ground):
        """One launch, s seconds in: shake, climb faster and faster, leave smoke, and say what it was worth."""
        sprite = self._rocket(t, 1.0)
        fly = max(0.0, s - IGNITE)
        up = fly * fly * (ground + 90) / (FLY * FLY)
        shake = int(s * 30) % 2 * 2 - 1 if s < IGNITE else 0
        tick = int(s * 10) / 10
        for k in range(int(FLY * 8)):  # puffs stay where they were made, grow in steps and fade
            born = IGNITE * 0.4 + k / 8
            age = tick - born
            if 0 <= age < 0.9:
                y = ground - max(0.0, born - IGNITE) ** 2 * (ground + 90) / (FLY * FLY) + 4
                if y > -10:
                    r, x = 4 + age * 9, cx + ((k * 7) % 11 - 5) * (1 + age)
                    d.ellipse((x - r, y - r, x + r, y + r), fill=blend((200, 208, 224), SPACE, age / 0.9))
        y = int(ground - 76 - up)
        if y > -110:
            flame = 14 + int(s * 24) % 3 * 5
            if s > 0.25:
                d.polygon([(cx - 6 + shake, y + 73), (cx + 6 + shake, y + 73), (cx + shake, y + 73 + flame)], fill=(248, 144, 48))
                d.polygon([(cx - 3 + shake, y + 73), (cx + 3 + shake, y + 73), (cx + shake, y + 73 + flame // 2)], fill=(248, 232, 160))
            img.paste(sprite, (cx - 17 + shake, y), sprite)
        if s > IGNITE + 0.8:
            d.text((cx, ground - 24 - int(min(1.0, s - IGNITE - 0.8) * 20)), f"+{xp}", font=font(26, "bold"), fill=GOLD, anchor="ms")

    # ------------------------------------------------------------ star map
    def _rings(self):
        w, h = self.size
        cx, cy = w / 2, h / 2 + (14 if self.portrait else 12)
        outer = (w / 2 - 34, h / 2 - (76 if self.portrait else 42))
        return cx, cy, [(outer[0] * k, outer[1] * k) for k in (0.36, 0.58, 0.8, 1.0)]

    @staticmethod
    def _ring_of(t, now):
        ts = due_ts(t)
        if ts is None:
            return 3
        days = (datetime.fromtimestamp(ts).date() - datetime.fromtimestamp(now).date()).days
        return 0 if days <= 0 else 1 if days <= 7 else 2

    def _draw_map(self, now):
        w, h = self.size
        S = SS
        img, d = self._space()
        cx, cy, rings = self._rings()
        for rx, ry in rings:
            d.ellipse(((cx - rx) * S, (cy - ry) * S, (cx + rx) * S, (cy + ry) * S), outline=(32, 40, 72), width=S)
        for r, c in ((26, (40, 32, 40)), (20, (88, 60, 40)), (15, (248, 200, 96))):
            d.ellipse(((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S), fill=c)
        for (rx, ry), name in zip(rings, ("today", "week", "later", "no date")):
            d.text((cx * S, (cy - ry - 3) * S), name, font=font(10 * S), fill=(96, 104, 144), anchor="ms")
        todo = self._open(now)
        accent = ACCENTS.get(self.cfg["accent"], ACCENTS["blue"])
        d.text((14 * S, 28 * S), ellipsize(self.cfg["title"] or "Tasks", font(20 * S, "bold"), 130 * S),
               font=font(20 * S, "bold"), fill=accent, anchor="ls")
        late = sum(1 for t in todo if (due_ts(t) or now) < now)
        d.text(((w - 14) * S, 28 * S), f"{len(todo)} open", font=font(15 * S, "semibold"), fill=WHITE, anchor="rs")
        d.text(((w - 14) * S, 46 * S), f"{late} late" if late else f"{self.book.count_today(now)} done today",
               font=font(13 * S), fill=LATE if late else DIM, anchor="rs")
        if not todo:
            d.text((cx * S, (cy + 48) * S), "Nothing in orbit", font=font(18 * S, "semibold"), fill=DIM, anchor="ms")
        return img.resize((w, h), Image.LANCZOS)

    def _planet(self, r, color, late, active):
        key = (r, color, late, active)
        if key not in self._planets:
            k, n = 4, 2 * r + 14
            im = Image.new("RGBA", (n * k, n * k), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            c = n * k / 2
            if late:
                d.ellipse((c - (r + 5) * k, c - (r + 5) * k, c + (r + 5) * k, c + (r + 5) * k), outline=LATE, width=2 * k)
            elif active:
                d.ellipse((c - (r + 5) * k, c - (r + 5) * k, c + (r + 5) * k, c + (r + 5) * k), outline=GOLD, width=2 * k)
            d.ellipse((c - r * k, c - r * k, c + r * k, c + r * k), fill=color)
            d.pieslice((c - r * k, c - r * k, c + r * k, c + r * k), 0, 180, fill=blend(color, (0, 0, 0), 0.25))
            self._planets[key] = im.resize((n, n), Image.LANCZOS)
        return self._planets[key]

    def _live_map(self, now):
        img = self._img.copy()
        d = ImageDraw.Draw(img)
        cx, cy, rings = self._rings()
        turn = now * 2 * math.pi / 420  # everything turns together, so labels never drift into each other
        f = font(12, "semibold")
        taken, labels = [(cx - 27, cy - 27, cx + 27, cy + 27)], []
        for i, t in enumerate(self._open(now)[:9 if self.portrait else 10]):
            rx, ry = rings[self._ring_of(t, now)]
            a = i * 2.39996 + turn
            x, y = round(cx + rx * math.cos(a)), round(cy + ry * math.sin(a))
            r = 6 + 2 * t["priority"] + min(3, t["estimate"] // 40)
            late = (due_ts(t) or now) < now
            sprite = self._planet(r, task_color(t), late, t["id"] == self.book.active)
            img.paste(sprite, (x - sprite.width // 2, y - sprite.height // 2), sprite)
            taken.append((x - r - 2, y - r - 2, x + r + 2, y + r + 2))
            labels.append((ellipsize(t["text"], f, 88), x, y, r))
        for label, x, y, r in labels:  # under the planet, or above it, or not at all where it is crowded
            half = f.getlength(label) / 2
            lx = min(self.size[0] - 4 - half, max(4 + half, x))
            for ly in (y + r + 16, y - r - 8):
                box = (lx - half - 2, ly - 11, lx + half + 2, ly + 3)
                if not any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in taken):
                    taken.append(box)
                    d.text((lx, ly), label, font=f, fill=WHITE, anchor="ms")
                    break
        return img

    # ------------------------------------------------------------ board
    def _draw_board(self, now):
        w, h = self.size
        S = SS
        t_ = THEMES.get(self.cfg["theme"], THEMES["dark"])
        accent = ACCENTS.get(self.cfg["accent"], ACCENTS["blue"])
        img = Image.new("RGB", (w * S, h * S), t_["bg"])
        d = ImageDraw.Draw(img)
        todo = self._open(now)
        doing = [t for t in todo if t["doing"]]
        groups = (("To do", [t for t in todo if not t["doing"]], t_["muted"]), ("Doing", doing, accent),
                  ("Done today", self.book.done_today(now)[::-1], (48, 208, 88)))
        for g, (name, tasks, color) in enumerate(groups):
            if self.portrait:
                x, y, cw, rows, lines = 12, 12 + g * 156, w - 24, 3, 1
            else:
                x, y, cw, rows, lines = 8 + g * 156, 10, 152, 5, 2
            d.text(((x + 4) * S, (y + 18) * S), name, font=font(15 * S, "semibold"), fill=color, anchor="ls")
            d.text(((x + cw - 4) * S, (y + 18) * S), str(len(tasks)), font=font(15 * S, "semibold"), fill=t_["muted"], anchor="rs")
            d.rectangle(((x + 4) * S, (y + 25) * S, (x + cw - 4) * S, (y + 26) * S), fill=color)
            ch = 36 if lines == 1 else 50
            more = len(tasks) - rows
            for i, t in enumerate(tasks[:rows]):
                cy = y + 32 + i * (ch + 5)
                d.rounded_rectangle((x * S, cy * S, (x + cw) * S, (cy + ch) * S), radius=7 * S, fill=t_["card"])
                d.rounded_rectangle((x * S, cy * S, (x + 4) * S, (cy + ch) * S), radius=2 * S, fill=task_color(t))
                due, late = ("", False) if t["done"] else due_text(t, now)
                f, dw = font(13 * S), font(11 * S).getlength(due) + 8 * S if due else 0
                tc = t_["muted"] if t["done"] else t_["text"]
                if lines == 1:
                    d.text(((x + 13) * S, (cy + 23) * S), ellipsize(t["text"], f, (cw - 22) * S - dw), font=f, fill=tc, anchor="ls")
                    d.text(((x + cw - 8) * S, (cy + 23) * S), due, font=font(11 * S), fill=LATE if late else t_["muted"], anchor="rs")
                else:
                    text = wrap(t["text"], f, (cw - 20) * S, 1 if due else 2)
                    for k, line in enumerate(text):
                        d.text(((x + 12) * S, (cy + (20 if len(text) > 1 or due else 30) + k * 17) * S), line, font=f, fill=tc, anchor="ls")
                    if due:
                        d.text(((x + 12) * S, (cy + 38) * S), due, font=font(11 * S), fill=LATE if late else t_["muted"], anchor="ls")
            if more > 0:
                d.text(((x + cw - 26) * S, (y + 18) * S), f"+{more} more ·", font=font(10 * S), fill=t_["muted"], anchor="rs")
        return img.resize((w, h), Image.LANCZOS)

    # ------------------------------------------------------------ list
    def _draw_list(self, now):
        c = self.cfg
        t = THEMES.get(c["theme"], THEMES["dark"])
        accent = ACCENTS.get(c["accent"], ACCENTS["blue"])
        w, h = self.size
        S = SS
        img = Image.new("RGB", (w * S, h * S), t["bg"])
        d = ImageDraw.Draw(img)
        m = 20
        todo, done = self._open(now), self.book.done_today(now)
        shown = todo + (done if c["show_done"] else [])

        # header: big coloured title, how many are left, how far the day is
        d.text((m * S, 48 * S), ellipsize(c["title"] or "Tasks", font(32 * S, "bold"), (w - 150) * S),
               font=font(32 * S, "bold"), fill=accent, anchor="ls")
        d.text(((w - m) * S, 48 * S), str(len(todo)), font=font(32 * S, "bold"), fill=t["text"], anchor="rs")
        total = len(todo) + len(done)
        if total:
            d.text(((w - m) * S, 70 * S), f"{len(done)} of {total} done", font=font(14 * S), fill=t["muted"], anchor="rs")
            d.rounded_rectangle((m * S, 62 * S, (m + 140) * S, 66 * S), radius=2 * S, fill=t["sep"])
            if done:
                d.rounded_rectangle((m * S, 62 * S, (m + max(4, 140 * len(done) / total)) * S, 66 * S), radius=2 * S, fill=accent)

        top, row_h = 84, (40 if self.portrait else 37)
        max_rows = max(1, (h - top - 6) // row_h)
        if not shown:
            d.text((w / 2 * S, (h / 2 + 10) * S), "All done" if self.book.tasks else "No tasks", font=font(24 * S, "semibold"),
                   fill=t["muted"], anchor="ms")
            d.text((w / 2 * S, (h / 2 + 36) * S), "Nice work!" if self.book.tasks else "Add tasks in the app",
                   font=font(15 * S), fill=t["muted"], anchor="ms")
        overflow = len(shown) - max_rows
        rows = shown[:max_rows - 1] + [None] if overflow > 0 else shown
        f, small, r = font(19 * S), font(13 * S, "semibold"), 11
        for i, task in enumerate(rows):
            y0 = top + i * row_h
            cy, cx, tx = y0 + row_h / 2, m + r, m + 2 * r + 14
            if task is None:
                d.text((tx * S, (cy + 6) * S), f"+{overflow + 1} more", font=font(17 * S), fill=t["muted"], anchor="ls")
                break
            box = ((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S)
            if task["done"]:
                d.ellipse(box, fill=accent)
                d.line([((cx - 5) * S, cy * S), ((cx - 1.5) * S, (cy + 4) * S), ((cx + 5.5) * S, (cy - 4.5) * S)],
                       fill=(255, 255, 255), width=int(2.4 * S), joint="curve")
            else:
                d.ellipse(box, outline=PRIORITY_COLORS[task["priority"]] if task["priority"] else t["ring"], width=2 * S)
                if task["id"] == self.book.active:
                    d.ellipse(((cx - 5) * S, (cy - 5) * S, (cx + 5) * S, (cy + 5) * S), fill=accent)
            right = (w - m) * S
            due, late = ("", False) if task["done"] else due_text(task, now)
            if due:
                d.text((right, (cy + 5) * S), due, font=small, fill=LATE if late else t["muted"], anchor="rs")
                right -= small.getlength(due) + 10 * S
            if task["steps"] and not task["done"]:
                s = f"{sum(x['done'] for x in task['steps'])}/{len(task['steps'])}"
                d.text((right, (cy + 5) * S), s, font=small, fill=accent, anchor="rs")
                right -= small.getlength(s) + 10 * S
            if task["tag"] and not task["done"]:
                d.ellipse((right - 9 * S, (cy - 4) * S, right, (cy + 5) * S), fill=tag_color(task["tag"]))
                right -= 18 * S
            d.text((tx * S, (cy + 7) * S), ellipsize(task["text"], f, right - tx * S), font=f,
                   fill=t["muted"] if task["done"] else t["text"], anchor="ls")
            if i < len(rows) - 1:
                d.line((tx * S, (y0 + row_h) * S, (w - m) * S, (y0 + row_h) * S), fill=t["sep"], width=S)
        return img.resize((w, h), Image.LANCZOS)

    def build_settings(self):
        from ..task_manager import TaskManager
        return TaskManager(self)
