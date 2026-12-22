"""Calendar mode: this month at a glance, plus countdowns to your own dates."""
import calendar
from datetime import date

from PIL import Image, ImageDraw
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton)

from ..draw import ellipsize
from ..fonts import font
from .base import Mode, panel

ACCENT = (248, 68, 56)
THEMES = {
    "dark": dict(bg=(16, 16, 16), panel=(32, 32, 32), text=(248, 248, 248), muted=(152, 152, 160)),
    "light": dict(bg=(240, 240, 240), panel=(224, 224, 224), text=(24, 24, 32), muted=(112, 112, 120)),
}
MAX_EVENTS = 3


def parse_date(s):
    try:
        return date.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def next_occurrence(event, today):
    """The date this event next falls on (today counts), or None if it is over."""
    d = parse_date(event.get("date"))
    if d is None:
        return None
    if not event.get("yearly"):
        return d if d >= today else None
    for year in (today.year, today.year + 1):
        try:
            when = d.replace(year=year)
        except ValueError:  # 29 February in a normal year
            when = date(year, 3, 1)
        if when >= today:
            return when
    return None


def upcoming(events, today):
    out = [(next_occurrence(e, today), e["name"]) for e in events]
    return sorted((when, name) for when, name in out if when is not None)


def countdown(days):
    return "today" if days == 0 else ("tomorrow" if days == 1 else f"in {days} days")


class CalendarMode(Mode):
    id = "calendar"
    name = "Calendar"
    group = "Time"
    description = "This month at a glance, with countdowns to the dates that matter: deadlines, birthdays, trips."
    DEFAULTS = {"events": [], "week_start": "mon", "theme": "dark"}

    def __init__(self, settings):
        super().__init__(settings)
        self.cfg["events"] = [{"name": e["name"], "date": e["date"], "yearly": bool(e.get("yearly"))}
                              for e in self.cfg["events"]
                              if isinstance(e, dict) and isinstance(e.get("name"), str) and parse_date(e.get("date"))]
        self._key = None
        self._img = None

    def fps(self):
        return 1.0

    # ------------------------------------------------------------ render
    def _grid(self, d, t, x0, y0, cell_w, row_h, today, event_days):
        first = 6 if self.cfg["week_start"] == "sun" else 0
        names = ["M", "T", "W", "T", "F", "S", "S"]
        names = names[first:] + names[:first]
        for i, n in enumerate(names):
            d.text((x0 + i * cell_w + cell_w / 2, y0), n, font=font(12, "semibold"), fill=t["muted"], anchor="ms")
        f = font(17)
        for r, week in enumerate(calendar.Calendar(first).monthdayscalendar(today.year, today.month)):
            for c, day in enumerate(week):
                if not day:
                    continue
                cx, cy = x0 + c * cell_w + cell_w / 2, y0 + 26 + r * row_h
                weekend = (c + first) % 7 >= 5
                if day == today.day:
                    d.ellipse((cx - 15, cy - 15, cx + 15, cy + 15), fill=ACCENT)
                    d.text((cx, cy), str(day), font=font(17, "bold"), fill=(255, 255, 255), anchor="mm")
                else:
                    d.text((cx, cy), str(day), font=f, fill=t["muted"] if weekend else t["text"], anchor="mm")
                    if day in event_days:
                        d.ellipse((cx - 2, cy + 12, cx + 2, cy + 16), fill=ACCENT)

    def render(self, now):
        today = date.fromtimestamp(now)
        c = self.cfg
        key = (today, repr(c["events"]), c["week_start"], c["theme"], self.size)
        if key == self._key:
            return self._img
        t = THEMES.get(c["theme"], THEMES["dark"])
        w, h = self.size
        img = Image.new("RGB", (w, h), t["bg"])
        d = ImageDraw.Draw(img)
        soon = upcoming(c["events"], today)
        event_days = {when.day for when, _ in soon if (when.year, when.month) == (today.year, today.month)}

        month = today.strftime("%B")
        d.text((16, 34), month, font=font(22, "bold"), fill=ACCENT, anchor="ls")
        d.text((16 + d.textlength(month + " ", font=font(22, "bold")), 34), str(today.year), font=font(22),
               fill=t["muted"], anchor="ls")
        if self.portrait:
            self._grid(d, t, 13, 66, 42, 38, today, event_days)
            x0, x1, y = 16, w - 16, 322
        else:
            self._grid(d, t, 8, 62, 40, 38, today, event_days)
            x0, x1 = 304, w - 12
            d.rounded_rectangle((x0 - 10, 10, w - 6, h - 10), radius=14, fill=t["panel"])
            d.text((x0, 36), today.strftime("%A").upper(), font=font(13, "semibold"), fill=ACCENT, anchor="ls")
            d.text((x0 - 3, 96), str(today.day), font=font(60, "bold"), fill=t["text"], anchor="ls")
            y = 118
        d.text((x0, y), "COMING UP", font=font(12, "semibold"), fill=t["muted"], anchor="ls")
        if not soon:
            d.text((x0, y + 28), "No dates yet", font=font(16, "semibold"), fill=t["text"], anchor="ls")
            d.text((x0, y + 48), "Add some in the app", font=font(13), fill=t["muted"], anchor="ls")
        step = 44 if self.portrait else 58
        for i, (when, name) in enumerate(soon[:MAX_EVENTS]):
            days = (when - today).days
            top = y + 26 + i * step
            stamp = f"{countdown(days)} · {when.day} {when.strftime('%b')}"
            col = ACCENT if days <= 1 else t["muted"]
            if self.portrait:  # name left, countdown right, on one line
                tw = d.textlength(stamp, font=font(14))
                d.text((x0, top), ellipsize(name, font(17, "semibold"), x1 - x0 - tw - 12), font=font(17, "semibold"),
                       fill=t["text"], anchor="ls")
                d.text((x1, top), stamp, font=font(14), fill=col, anchor="rs")
            else:
                d.text((x0, top), ellipsize(name, font(16, "semibold"), x1 - x0), font=font(16, "semibold"),
                       fill=t["text"], anchor="ls")
                d.text((x0, top + 20), stamp, font=font(13), fill=col, anchor="ls")
        self._img, self._key = img, key
        return img

    # ------------------------------------------------------------ settings
    def build_settings(self):
        w, form = panel(self)

        add_row = QHBoxLayout()
        name = QLineEdit()
        name.setPlaceholderText("Deadline, birthday, trip…")
        when = QDateEdit(QDate.currentDate())
        when.setCalendarPopup(True)
        when.setDisplayFormat("d MMM yyyy")
        yearly = QCheckBox("Every year")
        add = QPushButton("Add")
        add_row.addWidget(name, 1)
        add_row.addWidget(when)
        add_row.addWidget(yearly)
        add_row.addWidget(add)
        form.addRow(add_row)

        lw = QListWidget()
        lw.setMinimumHeight(110)
        lw.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        form.addRow(lw)

        def fill():
            lw.clear()
            for i, e in sorted(enumerate(self.cfg["events"]), key=lambda x: x[1]["date"]):
                d = parse_date(e["date"])
                item = QListWidgetItem(f"{d.day} {d.strftime('%b %Y')}  ·  {e['name']}"
                                       + ("  (every year)" if e.get("yearly") else ""))
                item.setData(Qt.ItemDataRole.UserRole, i)
                lw.addItem(item)

        def on_add():
            text = name.text().strip()
            if text:
                self.set("events", list(self.cfg["events"]) + [
                    {"name": text, "date": when.date().toString("yyyy-MM-dd"), "yearly": yearly.isChecked()}])
                name.clear()
                fill()

        def on_remove():
            gone = {i.data(Qt.ItemDataRole.UserRole) for i in lw.selectedItems()}
            self.set("events", [e for i, e in enumerate(self.cfg["events"]) if i not in gone])
            fill()

        add.clicked.connect(on_add)
        name.returnPressed.connect(on_add)
        remove = QPushButton("Remove selected")
        remove.clicked.connect(on_remove)
        form.addRow("", remove)

        week = QComboBox()
        week.addItem("Monday", "mon")
        week.addItem("Sunday", "sun")
        week.setCurrentIndex(max(0, week.findData(self.cfg["week_start"])))
        week.currentIndexChanged.connect(lambda: self.set("week_start", week.currentData()))
        form.addRow("Week starts on:", week)

        theme = QComboBox()
        theme.addItem("Dark", "dark")
        theme.addItem("Light", "light")
        theme.setCurrentIndex(max(0, theme.findData(self.cfg["theme"])))
        theme.currentIndexChanged.connect(lambda: self.set("theme", theme.currentData()))
        form.addRow("Theme:", theme)

        fill()
        return w
