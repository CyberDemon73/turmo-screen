"""Progress mode: how far along the day, week, month and year are, plus one goal of your own."""
import calendar
from datetime import date, datetime, timedelta

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QCheckBox, QDateEdit, QHBoxLayout, QLabel, QLineEdit, QSpinBox

from ..draw import BG, BLUE, GREEN, MUTED, ORANGE, PANEL, PURPLE, TEXT, bar, canvas, ellipsize
from ..fonts import font
from .base import Mode, panel
from .calendar import parse_date

GOAL_COLOR = (248, 200, 80)
DAY = 86400


def fmt_left(seconds):
    seconds = max(0, int(seconds))
    d, h, m = seconds // DAY, seconds % DAY // 3600, seconds % 3600 // 60
    if d:
        return f"{d}d {h}h left"
    return f"{h}h {m:02d}m left" if h else f"{m}m left"


def span(start, end, now):
    """(fraction done, seconds left) of the interval [start, end) at `now`, clamped."""
    total = (end - start).total_seconds()
    if total <= 0:
        return 1.0, 0
    done = (now - start).total_seconds()
    return max(0.0, min(1.0, done / total)), max(0, total - done)


class ProgressMode(Mode):
    id = "progress"
    name = "Progress"
    group = "Time"
    description = ("How much of the day, week, month and year is already gone, and how far you are "
                   "towards a goal date of your own.")
    DEFAULTS = {"day_start": 0, "day_end": 24, "goal_on": False, "goal_name": "My goal", "goal_start": "",
                "goal_end": ""}

    def __init__(self, settings):
        super().__init__(settings)
        self._key = None
        self._img = None

    def fps(self):
        return 1.0

    def rows(self, now):
        """[(label, fraction, detail, colour)] at datetime `now`."""
        c = self.cfg
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        lo, hi = max(0, min(23, int(c["day_start"]))), max(1, min(24, int(c["day_end"])))
        if hi <= lo:
            lo, hi = 0, 24
        start, end = midnight + timedelta(hours=lo), midnight + timedelta(hours=hi)
        frac, left = span(start, end, now)
        if (lo, hi) == (0, 24):
            out = [("Day", frac, fmt_left(left), ORANGE)]
        elif now < start:
            out = [("Workday", 0.0, f"starts {lo:02d}:00", ORANGE)]
        else:
            out = [("Workday", frac, fmt_left(left) if now < end else "done for today", ORANGE)]

        def row(label, a, b, color):
            frac, left = span(a, b, now)
            return label, frac, fmt_left(left), color

        week = midnight - timedelta(days=now.weekday())
        month = midnight.replace(day=1)
        year = midnight.replace(month=1, day=1)
        out.append(row("Week", week, week + timedelta(days=7), BLUE))
        out.append(row("Month", month, month + timedelta(days=calendar.monthrange(now.year, now.month)[1]), PURPLE))
        out.append(row("Year", year, year.replace(year=now.year + 1), GREEN))

        g0, g1 = parse_date(c["goal_start"]), parse_date(c["goal_end"])
        if c["goal_on"] and g0 and g1 and g1 > g0:
            a, b = datetime.combine(g0, datetime.min.time()), datetime.combine(g1, datetime.min.time())
            frac, left = span(a, b, now)
            detail = "not started" if now < a else (fmt_left(left) if now < b else "reached")
            out.append((c["goal_name"].strip() or "Goal", frac, detail, GOAL_COLOR))
        return out

    def render(self, now):
        c = self.cfg
        key = (int(now // 20), self.size, tuple(sorted((k, str(v)) for k, v in c.items())))
        if key == self._key:
            return self._img
        dt = datetime.fromtimestamp(now)
        w, h = self.size
        img, d = canvas(BG, self.size)
        day, month = ("%a", "%b") if self.portrait else ("%A", "%B")
        d.text((16, 32), f"{dt.strftime(day)} {dt.day} {dt.strftime(month)}", font=font(19, "semibold"), fill=TEXT,
               anchor="ls")
        d.text((w - 16, 32), dt.strftime("%H:%M"), font=font(19), fill=MUTED, anchor="rs")
        rows = self.rows(dt)
        top = 46
        row_h = min(72, (h - top - 8) / len(rows))
        for i, (label, frac, detail, color) in enumerate(rows):
            y = top + i * row_h
            pct = f"{frac * 100:.1f}%"
            pw = d.textlength(pct, font=font(20, "bold"))
            d.text((w - 16, y + 24), pct, font=font(20, "bold"), fill=color, anchor="rs")
            lw = d.textlength(label + "  ", font=font(16, "semibold"))
            label = ellipsize(label, font(16, "semibold"), w - 32 - pw - 110)
            d.text((16, y + 24), label, font=font(16, "semibold"), fill=TEXT, anchor="ls")
            d.text((16 + min(lw, w - 32 - pw - 100), y + 24), detail, font=font(13), fill=MUTED, anchor="ls")
            bar(d, 16, y + 32, w - 32, 10, PANEL)
            if frac > 0:
                bar(d, 16, y + 32, (w - 32) * frac, 10, color)
        self._img, self._key = img, key
        return img

    def build_settings(self):
        w, form = panel(self)

        hours = QHBoxLayout()
        for key, label, lo, hi in (("day_start", "from", 0, 23), ("day_end", "to", 1, 24)):
            sb = QSpinBox()
            sb.setRange(lo, hi)
            sb.setSuffix(":00")
            sb.setValue(int(self.cfg[key]))
            sb.valueChanged.connect(lambda v, k=key: self.set(k, v))
            hours.addWidget(QLabel(label))
            hours.addWidget(sb)
        hours.addStretch(1)
        form.addRow("Day runs:", hours)
        hint = QLabel("Set e.g. 9:00 to 18:00 to track your workday instead of the whole day.")
        hint.setStyleSheet("color: palette(placeholder-text);")
        form.addRow("", hint)

        goal_on = QCheckBox("Show a goal of my own")
        goal_on.setChecked(bool(self.cfg["goal_on"]))
        goal_on.toggled.connect(lambda v: self.set("goal_on", v))
        form.addRow("", goal_on)
        goal = QLineEdit(self.cfg["goal_name"])
        goal.textChanged.connect(lambda v: self.set("goal_name", v))
        form.addRow("Goal:", goal)

        today = date.today()
        dates = QHBoxLayout()
        for key, label, fallback in (("goal_start", "from", today), ("goal_end", "to", today + timedelta(days=30))):
            value = parse_date(self.cfg[key]) or fallback
            if not parse_date(self.cfg[key]):
                self.set(key, value.isoformat())
            de = QDateEdit(QDate(value.year, value.month, value.day))
            de.setCalendarPopup(True)
            de.setDisplayFormat("d MMM yyyy")
            de.dateChanged.connect(lambda q, k=key: self.set(k, q.toString("yyyy-MM-dd")))
            dates.addWidget(QLabel(label))
            dates.addWidget(de)
        dates.addStretch(1)
        form.addRow("Goal dates:", dates)
        return w
