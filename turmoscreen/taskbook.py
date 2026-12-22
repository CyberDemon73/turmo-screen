"""The task list behind the Tasks mode: plain-language entry, due dates, repeats, a timer, points and streaks.

No drawing and no Qt here. The window edits tasks on its thread while the engine ticks the timer on another, so every
change happens under one lock and replaces the list instead of changing it in place.
"""
import math
import re
import threading
import time
from datetime import date, datetime, timedelta

PRIORITIES = ("None", "Low", "Medium", "High")
REPEATS = {"": "Never", "daily": "Every day", "weekdays": "Every weekday", "weekly": "Every week", "monthly": "Every month"}
RANKS = ("Cadet", "Navigator", "Pilot", "Commander", "Captain", "Admiral", "Legend")
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
HISTORY_DAYS = 400
TICK_SAVE = 60        # the running timer is written down this often, so a crash costs a minute at most
SLEEP_GAP = 120       # a longer pause between two ticks means the computer slept: not counted
LATE_NOTICE = 12 * 3600


# ---------------------------------------------------------------- dates
def parse_due(s):
    """(datetime, has a time of day) of a stored due date, or None."""
    if not isinstance(s, str) or not s:
        return None
    try:
        return datetime.fromisoformat(s), "T" in s
    except ValueError:
        return None


def due_ts(task):
    """When a task becomes overdue: at its time, or at the end of its day. None without a due date."""
    p = parse_due(task.get("due"))
    if p is None:
        return None
    when, timed = p
    return (when if timed else when.replace(hour=23, minute=59, second=59)).timestamp()


def due_text(task, now):
    """Short words for a due date: ("in 2h 15m", overdue?)."""
    p = parse_due(task.get("due"))
    if p is None:
        return "", False
    when, timed = p
    today = datetime.fromtimestamp(now)
    days = (when.date() - today.date()).days
    clock = when.strftime(" %H:%M") if timed else ""
    late = due_ts(task) < now
    if late:
        ago = now - due_ts(task)
        if timed and ago < 86400:
            m = int(ago // 60)
            return (f"{m} min late" if m < 60 else f"{m // 60}h {m % 60:02d}m late"), True
        return f"{max(1, -days)}d late", True
    if days == 0:
        if timed:
            m = math.ceil((when.timestamp() - now) / 60)
            return (f"in {m} min" if m < 60 else f"in {m // 60}h {m % 60:02d}m"), False
        return "today", False
    if days == 1:
        return "tomorrow" + clock, False
    if days < 7:
        return when.strftime("%a") + clock, False
    return f"{when.day} {when.strftime('%b')}", False


def add_month(d, day):
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    last = ((date(y, m, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
    return d.replace(year=y, month=m, day=min(day, last))


def next_due(task, now):
    """The next due date of a repeating task, always after today."""
    when, timed = parse_due(task.get("due")) or (datetime.fromtimestamp(now), False)
    today, day = datetime.fromtimestamp(now).date(), int(task.get("day") or when.day)
    for _ in range(5000):
        if task["repeat"] == "monthly":
            when = add_month(when, day)
        else:
            when += timedelta(days=7 if task["repeat"] == "weekly" else 1)
            while task["repeat"] == "weekdays" and when.weekday() > 4:
                when += timedelta(days=1)
        if when.date() > today:
            break
    return when.strftime("%Y-%m-%dT%H:%M" if timed else "%Y-%m-%d")


# ---------------------------------------------------------------- plain-language entry
def _take(pattern, text):
    """(match or None, text without the match)."""
    m = re.search(r"(?<!\S)(?:" + pattern + r")(?!\S)", text, re.IGNORECASE)
    return (m, (text[:m.start()] + " " + text[m.end():])) if m else (None, text)


def parse_entry(text, now=None):
    """A line like "Send report tomorrow 5pm !! #work ~45m every week > draft > review" as task fields."""
    now = datetime.fromtimestamp(time.time() if now is None else now)
    raw = text.strip()
    parts = [p.strip() for p in re.split(r"\s>\s", raw)]
    rest, out = parts[0], {}
    steps = [p for p in parts[1:] if p]

    m, rest = _take(r"!{1,3}", rest)
    if m:
        out["priority"] = len(m.group().strip())
    m, rest = _take(r"#([^\W\d][\w-]*)", rest)
    if m:
        out["tag"] = m.group(1)
    m, rest = _take(r"~(\d+(?:[.,]\d+)?)(m|min|h|hr|hours?)?", rest)
    if m:
        n = float(m.group(1).replace(",", "."))
        out["estimate"] = max(1, min(6000, round(n * 60 if (m.group(2) or "m").lower().startswith("h") else n)))

    day = clock = None
    m, rest = _take(r"every\s+(day|weekday|week|month|" + "|".join(DAYS) + ")", rest)
    if m:
        word = m.group(1).lower()
        out["repeat"] = {"day": "daily", "weekday": "weekdays", "month": "monthly"}.get(word, "weekly")
        day = now.date()
        if word in DAYS:
            day += timedelta(days=(DAYS.index(word) - day.weekday()) % 7)
        elif word == "weekday":
            while day.weekday() > 4:
                day += timedelta(days=1)

    m, rest = _take(r"in\s+(\d{1,3})\s*(m|min|mins|minutes?|h|hours?|d|days?|w|weeks?)", rest)
    if m:
        n, unit = int(m.group(1)), m.group(2)[0].lower()
        if unit in "mh":
            when = now + timedelta(minutes=n * (60 if unit == "h" else 1))
            day, clock = when.date(), (when.hour, when.minute)
        else:
            day = now.date() + timedelta(days=n * (7 if unit == "w" else 1))
    for pattern, days in (("today|tonight", 0), ("tomorrow|tmrw?", 1)):
        m, rest = _take(pattern, rest)
        if m:
            day = now.date() + timedelta(days=days)
            if m.group().strip().lower() == "tonight":
                clock = (20, 0)
    m, rest = _take(r"(?:(?:on|by|next)\s+)?(" + "|".join(DAYS) + r")|(?:on|by|next)\s+(mon|tue|wed|thu|fri|sat|sun)", rest)
    if m:
        want = [d[:3] for d in DAYS].index((m.group(1) or m.group(2)).lower()[:3])
        day = now.date() + timedelta(days=(want - now.weekday()) % 7 or 7)
    m, rest = _take(r"(?:(?:on|by)\s+)?(\d{4}-\d{2}-\d{2})", rest)
    if m:
        try:
            day = date.fromisoformat(m.group(1))
        except ValueError:
            rest += " " + m.group()
    names = "|".join(MONTHS)
    m, rest = _take(rf"(?:(?:on|by)\s+)?(?:(\d{{1,2}})\s+({names})[a-z]*|({names})[a-z]*\s+(\d{{1,2}}))", rest)
    if m:
        try:
            d = date(now.year, MONTHS.index((m.group(2) or m.group(3)).lower()) + 1, int(m.group(1) or m.group(4)))
            day = d if d >= now.date() else d.replace(year=d.year + 1)
        except ValueError:
            rest += " " + m.group()

    m, rest = _take(r"(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)|(?:at\s+)?(\d{1,2}):(\d{2})|at\s+(\d{1,2})", rest)
    if m:
        h = int(m.group(1) or m.group(4) or m.group(6))
        mi = int(m.group(2) or m.group(5) or 0)
        if m.group(3):
            h = h % 12 + (12 if m.group(3).lower() == "pm" else 0)
        if h < 24 and mi < 60:
            clock = (h, mi)
        else:
            rest += " " + m.group()
    if clock and day is None:
        day = now.date()
        if clock <= (now.hour, now.minute):
            day += timedelta(days=1)
    if day is not None:
        out["due"] = f"{day.isoformat()}T{clock[0]:02d}:{clock[1]:02d}" if clock else day.isoformat()
    if out.get("repeat") == "monthly":
        out["day"] = day.day
    title = re.sub(r"\s+", " ", rest).strip(" ,;-")
    if not title:  # nothing but keywords, e.g. a task called "Tomorrow": take it as it is
        return {"text": parts[0], "steps": [{"text": s, "done": False} for s in steps]} if parts[0] else {}
    out["text"] = title
    out["steps"] = [{"text": s, "done": False} for s in steps]
    return out


def describe(fields, now=None):
    """What was understood, for the hint under the entry box."""
    if not fields:
        return ""
    bits = [f"“{fields['text']}”"]
    p = parse_due(fields.get("due"))
    if p:
        when, timed = p
        days = (when.date() - datetime.fromtimestamp(time.time() if now is None else now).date()).days
        name = {0: "today", 1: "tomorrow"}.get(days, f"{when.strftime('%A')} {when.day} {when.strftime('%B')}")
        bits.append("due " + name + (when.strftime(" at %H:%M") if timed else ""))
    if fields.get("repeat"):
        bits.append(REPEATS[fields["repeat"]].lower())
    if fields.get("priority"):
        bits.append(PRIORITIES[fields["priority"]].lower() + " priority")
    if fields.get("tag"):
        bits.append("#" + fields["tag"])
    if fields.get("estimate"):
        bits.append(f"about {fields['estimate']} min")
    if fields.get("steps"):
        bits.append(f"{len(fields['steps'])} steps")
    return " · ".join(bits)


# ---------------------------------------------------------------- one task
def clean(t, i=0):
    """A well-formed task from whatever the settings file holds (it may be older or edited by hand), or None."""
    if not isinstance(t, dict) or not isinstance(t.get("text"), str) or not t["text"].strip():
        return None

    def number(key, lo, hi):
        v = t.get(key)
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        return max(lo, min(hi, v)) if ok else lo
    steps = t.get("steps") if isinstance(t.get("steps"), list) else []
    tag = t.get("tag")
    return {"id": t.get("id") if isinstance(t.get("id"), int) else time.time_ns() + i, "text": t["text"],
            "done": bool(t.get("done")), "priority": int(number("priority", 0, 3)),
            "due": t["due"] if parse_due(t.get("due")) else "", "tag": tag if isinstance(tag, str) else "",
            "repeat": t.get("repeat") if t.get("repeat") in REPEATS else "", "day": int(number("day", 0, 31)),
            "estimate": int(number("estimate", 0, 6000)), "spent": number("spent", 0, 1e8),
            "steps": [{"text": s["text"], "done": bool(s.get("done"))} for s in steps
                      if isinstance(s, dict) and isinstance(s.get("text"), str) and s["text"].strip()],
            "notes": t.get("notes") if isinstance(t.get("notes"), str) else "",
            "doing": bool(t.get("doing")), "done_at": number("done_at", 0, 1e11), "gained": int(number("gained", 0, 1000)),
            "reminded": t.get("reminded") if isinstance(t.get("reminded"), str) else ""}


def points(task, now):
    """What finishing a task is worth: harder and more urgent work earns more, and so does being on time."""
    ts = due_ts(task)
    return (10 + 5 * task["priority"] + min(30, task["estimate"] // 10) + min(10, 2 * len(task["steps"]))
            + (5 if ts is not None and now <= ts else 0))


def level_of(xp):
    """(level, share of the way to the next one, points still missing). Level n needs 50·n·(n-1) points."""
    level = int((1 + math.sqrt(1 + max(0, xp) / 12.5)) / 2)
    lo, hi = 50 * level * (level - 1), 50 * level * (level + 1)
    return level, (xp - lo) / (hi - lo), hi - xp


def rank_of(level):
    return RANKS[min(len(RANKS) - 1, (level - 1) // 3)]


# ---------------------------------------------------------------- the list
class TaskBook:
    def __init__(self, cfg, save):
        """cfg: the mode's settings section, with tasks, history, xp. save(key, value) stores one of them."""
        self.cfg, self._save = cfg, save
        self.lock = threading.RLock()
        self.rev = 0                    # goes up with every change
        self.active = None              # id of the task whose timer runs
        self._mark = self._saved = 0.0  # when its time was last added, and last written down
        self.launches = []              # tasks completed since the screen last looked: (task, points, time)
        self._notices = []
        self._undo = None
        tasks = [c for c in (clean(t, i) for i, t in enumerate(cfg.get("tasks") or [])) if c]
        seen, now = set(), time.time()
        for t in tasks:
            while t["id"] in seen:
                t["id"] += 1
            seen.add(t["id"])
            if t["done"] and not t["done_at"]:  # ticked off in an older version
                t["done_at"] = now
        cfg["tasks"] = tasks
        cfg["history"] = {k: [int(v[0]), int(v[1])] for k, v in cfg.get("history", {}).items()
                          if isinstance(v, list) and len(v) == 2 and all(isinstance(n, (int, float)) for n in v)}

    # --- reading
    @property
    def tasks(self):
        return self.cfg["tasks"]

    def get(self, tid):
        return next((t for t in self.tasks if t["id"] == tid), None)

    def open(self, smart=True, now=None):
        """Open tasks; smart: the one being timed first, then what is late, due soonest, most important."""
        now = time.time() if now is None else now
        todo = [t for t in self.tasks if not t["done"]]
        if not smart:
            return todo
        horizon = now + 7 * 86400  # beyond a week, the date says little about what to do now

        def key(t):
            ts = due_ts(t)
            return (t["id"] != self.active, not t["doing"], ts if ts is not None and ts < horizon else horizon,
                    -t["priority"], ts or math.inf)
        return sorted(todo, key=key)

    def done_today(self, now=None):
        day = date.fromtimestamp(time.time() if now is None else now)
        return [t for t in self.tasks if t["done"] and date.fromtimestamp(t["done_at"]) == day]

    def count_today(self, now=None):
        """Finished today, repeating ones included."""
        return self.cfg["history"].get(date.fromtimestamp(time.time() if now is None else now).isoformat(), [0, 0])[0]

    def streak(self, now=None):
        """Days in a row with something finished; today only has to join before it ends."""
        day, n = date.fromtimestamp(time.time() if now is None else now), 0
        if not self.cfg["history"].get(day.isoformat(), [0])[0]:
            day -= timedelta(days=1)
        while self.cfg["history"].get(day.isoformat(), [0])[0]:
            n, day = n + 1, day - timedelta(days=1)
        return n

    def tags(self):
        return sorted({t["tag"] for t in self.tasks if t["tag"]}, key=str.lower)

    def spent(self, task, now=None):
        """Seconds worked on a task, the running timer included."""
        extra = 0.0
        if task["id"] == self.active:
            extra = max(0.0, min(SLEEP_GAP, (time.time() if now is None else now) - self._mark))
        return task["spent"] + extra

    # --- changing
    def _store(self, tasks):
        self.rev += 1
        self._save("tasks", tasks)

    def _change(self, tid, **fields):
        self._store([{**t, **fields} if t["id"] == tid else t for t in self.tasks])

    def add(self, text, now=None):
        fields = parse_entry(text, now)
        if not fields:
            return None
        with self.lock:
            tid = time.time_ns()
            self._store(self.tasks + [clean({**fields, "id": tid})])
        return tid

    def edit(self, tid, **fields):
        with self.lock:
            t = self.get(tid)
            if t is not None and any(t.get(k) != v for k, v in fields.items()):
                if "due" in fields and fields["due"] != t["due"]:
                    fields["reminded"] = ""
                    p = parse_due(fields["due"])
                    fields["day"] = p[0].day if p else 0
                self._change(tid, **fields)

    def delete(self, ids):
        with self.lock:
            self._undo = self.tasks
            if self.active in ids:
                self.stop()
            self._store([t for t in self.tasks if t["id"] not in ids])

    def clear_done(self):
        self.delete([t["id"] for t in self.tasks if t["done"]])

    def undo(self):
        """Bring back what the last delete removed, without touching anything changed since."""
        with self.lock:
            if self._undo:
                have = {t["id"] for t in self.tasks}
                gone = [(i, t) for i, t in enumerate(self._undo) if t["id"] not in have]
                tasks = list(self.tasks)
                for i, t in gone:
                    tasks.insert(min(i, len(tasks)), t)
                self._undo = None
                self._store(tasks)

    @property
    def can_undo(self):
        return self._undo is not None

    def reorder(self, ids):
        """Put these tasks in this order; the others keep their places."""
        with self.lock:
            by_id = {t["id"]: t for t in self.tasks}
            order = iter([by_id[i] for i in ids if i in by_id])
            moved = {i for i in ids if i in by_id}
            self._store([next(order) if t["id"] in moved else t for t in self.tasks])

    def _score(self, day, count, xp):
        h = dict(self.cfg["history"])
        n, p = h.get(day, [0, 0])
        h[day] = [max(0, n + count), max(0, p + xp)]
        if not h[day][0]:
            del h[day]
        oldest = (date.today() - timedelta(days=HISTORY_DAYS)).isoformat()
        self._save("history", {k: v for k, v in h.items() if k >= oldest})
        before = level_of(self.cfg["xp"])[0]
        self._save("xp", max(0, self.cfg["xp"] + xp))
        after = level_of(self.cfg["xp"])[0]
        if after > before:
            name = rank_of(after)
            self._notices.append(("rank", f"Level {after}" + (f" · you are now {name}" if name != rank_of(before) else ""),
                                  f"{name} · {self.cfg['xp']:,} points"))

    def complete(self, tid, now=None):
        now = time.time() if now is None else now
        with self.lock:
            t = self.get(tid)
            if t is None or t["done"]:
                return
            if tid == self.active:
                self.stop(now)
                t = self.get(tid)
            xp = points(t, now)
            day = date.fromtimestamp(now).isoformat()
            if t["repeat"]:  # stays on the list for the next time
                self._change(tid, due=next_due(t, now), spent=0, doing=False, reminded="",
                             steps=[{**s, "done": False} for s in t["steps"]])
            else:
                self._change(tid, done=True, done_at=now, gained=xp, doing=False)
            self._score(day, 1, xp)
            self.launches = self.launches[-3:] + [(t, xp, now)]

    def reopen(self, tid):
        with self.lock:
            t = self.get(tid)
            if t is not None and t["done"]:
                self._score(date.fromtimestamp(t["done_at"]).isoformat(), -1, -t["gained"])
                self._change(tid, done=False, done_at=0, gained=0)

    def toggle_step(self, tid, i):
        with self.lock:
            t = self.get(tid)
            if t is not None and 0 <= i < len(t["steps"]):
                self._change(tid, steps=[{**s, "done": not s["done"]} if k == i else s for k, s in enumerate(t["steps"])])

    # --- the timer
    def start(self, tid, now=None):
        now = time.time() if now is None else now
        with self.lock:
            self.stop(now)
            t = self.get(tid)
            if t is not None and not t["done"]:
                self.active, self._mark, self._saved = tid, now, now
                self._change(tid, doing=True)

    def stop(self, now=None):
        with self.lock:
            t = self.get(self.active)
            if t is not None:
                spent = self.spent(t, now)
                self.active = None
                self._change(t["id"], spent=spent)
            self.active = None

    def tick(self, now, lead=10, remind=True):
        """Call about once a second: keeps the timer and notices what is due. [(kind, title, text)]."""
        with self.lock:
            t = self.get(self.active)
            if t is not None:
                gap, before = now - self._mark, t["spent"]
                spent = before + (gap if 0 <= gap < SLEEP_GAP else 0)
                limit = t["estimate"] * 60
                over = limit and before < limit <= spent
                self._mark = now
                if over:
                    self._notices.append(("time", "Planned time is up", f"{t['text']} · {t['estimate']} min"))
                if over or now - self._saved >= TICK_SAVE:
                    self._saved = now
                    self._change(t["id"], spent=spent)
                else:  # counted, but not worth a write to disk every second
                    self.cfg["tasks"] = [{**x, "spent": spent} if x["id"] == t["id"] else x for x in self.tasks]
            for t in self.tasks if remind else []:
                p = parse_due(t["due"]) if not t["done"] and t["due"] != t["reminded"] else None
                if p and p[1] and p[0].timestamp() - lead * 60 <= now < p[0].timestamp() + LATE_NOTICE:
                    text, late = due_text(t, now)
                    self._notices.append(("due", t["text"], f"Due {text}" if not late else text.capitalize()))
                    self._change(t["id"], reminded=t["due"])
            out, self._notices = self._notices, []
            return out

    def take_launches(self):
        with self.lock:
            out, self.launches = self.launches, []
            return out
