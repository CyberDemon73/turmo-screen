"""The Tasks page of the window: write a task in plain words, tick, time, sort and edit it."""
import time
from datetime import date, datetime, timedelta

from PySide6.QtCore import QDate, QEvent, QPointF, QRectF, QSize, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDateEdit, QFormLayout, QFrame,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
                               QPushButton, QSpinBox, QStyle, QStyledItemDelegate, QTimeEdit, QVBoxLayout, QWidget)

from .draw import fmt_clock
from .modes.tasks import ACCENTS, PRIORITY_COLORS, VIEWS, tag_color
from .taskbook import (PRIORITIES, REPEATS, describe, due_text, due_ts, level_of, parse_due, parse_entry, rank_of)
from .theme import ACCENT, CARD, DIM, FIELD, LINE, TEXT

ROW_H = 46
FILTERS = ("Open", "Today", "Later", "Done")
LATE = "#F85848"
ID = Qt.ItemDataRole.UserRole


class Progress(QWidget):
    """Rank, points, streak, and what was finished on each of the last 28 days."""

    def __init__(self, book):
        super().__init__()
        self.book = book
        self.setFixedHeight(54)

    def paintEvent(self, _):
        b, now = self.book, time.time()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        level, share, missing = level_of(b.cfg["xp"])
        f = p.font()
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(0, 0, 260, 20), Qt.AlignmentFlag.AlignVCenter, f"{rank_of(level)} · level {level}")
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(DIM))
        streak = b.streak(now)
        note = f"{b.count_today(now)} done today" + (f" · {streak} days in a row" if streak > 1 else "")
        p.drawText(QRectF(0, 34, 330, 18), Qt.AlignmentFlag.AlignVCenter, note + f" · {missing} points to go")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(LINE))
        p.drawRoundedRect(QRectF(0, 23, 240, 6), 3, 3)
        p.setBrush(QColor(ACCENT))
        if share > 0:
            p.drawRoundedRect(QRectF(0, 23, max(6, 240 * share), 6), 3, 3)
        size, gap, today = 13, 3, date.today()
        x0 = self.width() - 14 * (size + gap)
        if x0 > 330:
            for i in range(28):
                n = b.cfg["history"].get((today - timedelta(days=27 - i)).isoformat(), [0])[0]
                c = QColor(ACCENT if n else LINE)
                c.setAlpha(255 if not n else min(255, 90 + 45 * n))
                p.setBrush(c)
                p.drawRoundedRect(QRectF(x0 + i % 14 * (size + gap), 10 + i // 14 * (size + gap), size, size), 3, 3)


class Row(QStyledItemDelegate):
    """One task: circle, title, details, and a play button for its timer."""

    def __init__(self, book, parent):
        super().__init__(parent)
        self.book = book

    def sizeHint(self, option, index):
        return QSize(100, ROW_H)

    def paint(self, p, option, index):
        t = self.book.get(index.data(ID))
        if t is None:
            return
        now, r = time.time(), QRectF(option.rect).adjusted(2, 2, -2, -2)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        p.setPen(QPen(QColor(ACCENT), 1.4) if selected else Qt.PenStyle.NoPen)
        p.setBrush(QColor(FIELD if selected or option.state & QStyle.StateFlag.State_MouseOver else CARD))
        p.drawRoundedRect(r, 9, 9)
        cx, cy = r.left() + 20, r.center().y()
        ring = QColor(*PRIORITY_COLORS[t["priority"]]) if t["priority"] else QColor("#6A6878")
        p.setPen(QPen(QColor(ACCENT) if t["done"] else ring, 2))
        p.setBrush(QColor(ACCENT) if t["done"] else Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(cx - 9, cy - 9, 18, 18))
        if t["done"]:
            p.setPen(QPen(QColor("white"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(int(cx - 4), int(cy), int(cx - 1), int(cy + 4))
            p.drawLine(int(cx - 1), int(cy + 4), int(cx + 5), int(cy - 4))

        bits = []  # (text, colour) under the title
        due, late = ("", False) if t["done"] else due_text(t, now)
        if due:
            bits.append((due, LATE if late else DIM))
        if t["repeat"]:
            bits.append((REPEATS[t["repeat"]].lower(), DIM))
        if t["tag"]:
            bits.append(("#" + t["tag"], QColor(*tag_color(t["tag"]))))
        if t["steps"]:
            bits.append((f"{sum(s['done'] for s in t['steps'])}/{len(t['steps'])} steps", DIM))
        spent = self.book.spent(t, now)
        if spent >= 60 or t["id"] == self.book.active:
            bits.append((fmt_clock(spent) + (f" of {t['estimate']} min" if t["estimate"] else ""), DIM))
        elif t["estimate"]:
            bits.append((f"about {t['estimate']} min", DIM))
        x, width = r.left() + 40, r.width() - 40 - 46
        f = p.font()
        f.setStrikeOut(t["done"])
        p.setFont(f)
        p.setPen(QColor(DIM if t["done"] else TEXT))
        title = QRectF(x, r.top() + (4 if bits else 0), width, 20 if bits else r.height())
        p.drawText(title, Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(t["text"], Qt.TextElideMode.ElideRight, int(width)))
        f.setStrikeOut(False)
        f.setPointSizeF(max(7.0, f.pointSizeF() * 0.88))
        p.setFont(f)
        for text, color in bits:
            w = p.fontMetrics().horizontalAdvance(text)
            if x + w > r.right() - 46:
                break
            p.setPen(QColor(color))
            p.drawText(QRectF(x, r.top() + 23, w + 4, 16), Qt.AlignmentFlag.AlignVCenter, text)
            x += w + 14
        if not t["done"]:
            bx = r.right() - 24
            active = t["id"] == self.book.active
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ACCENT if active else LINE))
            p.drawEllipse(QRectF(bx - 12, cy - 12, 24, 24))
            p.setBrush(QColor("white"))
            if active:
                p.drawRect(QRectF(bx - 5, cy - 5, 3.5, 10))
                p.drawRect(QRectF(bx + 1.5, cy - 5, 3.5, 10))
            else:
                p.drawPolygon([QPointF(bx - 3.5, cy - 5.5), QPointF(bx - 3.5, cy + 5.5), QPointF(bx + 6, cy)])
        p.restore()


class TaskList(QListWidget):
    ticked, timed = Signal(object), Signal(object)
    moved = Signal()

    def __init__(self, book):
        super().__init__()
        self.setItemDelegate(Row(book, self))
        self.setMouseTracking(True)
        self.setMinimumHeight(ROW_H * 6 + 8)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setToolTip("Circle: done · Triangle: timer · Drag: reorder (sort by hand) · Del: delete")

    def mousePressEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if item is not None and event.button() == Qt.MouseButton.LeftButton:
            r = self.visualItemRect(item)
            x = event.position().x()
            if x < r.left() + 38 or x > r.right() - 44:
                (self.ticked if x < r.left() + 38 else self.timed).emit(item.data(ID))
                return
        super().mousePressEvent(event)

    def dropEvent(self, event):
        super().dropEvent(event)
        self.moved.emit()

    def ids(self):
        return [self.item(i).data(ID) for i in range(self.count())]


class Editor(QFrame):
    """Everything about the selected task. Changes are stored as they are made."""

    def __init__(self, book):
        super().__init__()
        self.setObjectName("bar")
        self.book, self.tid, self._filling = book, None, False
        form = QFormLayout(self)
        form.setContentsMargins(14, 12, 14, 12)
        form.setVerticalSpacing(8)
        self.text = QLineEdit()
        self.text.textEdited.connect(lambda v: v.strip() and self._set(text=v.strip()))
        form.addRow(self.text)

        self.has_due, self.day, self.has_time, self.at = QCheckBox("Due"), QDateEdit(), QCheckBox("at"), QTimeEdit()
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("ddd d MMM yyyy")
        self.at.setDisplayFormat("HH:mm")
        row = QHBoxLayout()
        for w in (self.day, self.has_time, self.at):
            row.addWidget(w)
        row.addStretch(1)
        form.addRow(self.has_due, row)
        self.has_due.toggled.connect(self._due_changed)
        self.has_time.toggled.connect(self._due_changed)
        self.day.dateChanged.connect(self._due_changed)
        self.at.timeChanged.connect(self._due_changed)

        self.repeat = QComboBox()
        for k, v in REPEATS.items():
            self.repeat.addItem(v, k)
        self.repeat.currentIndexChanged.connect(self._repeat_changed)
        form.addRow("Repeat:", self.repeat)
        self.priority = QComboBox()
        self.priority.addItems(PRIORITIES)
        self.priority.currentIndexChanged.connect(lambda i: self._set(priority=i))
        self.estimate = QSpinBox()
        self.estimate.setRange(0, 6000)
        self.estimate.setSingleStep(5)
        self.estimate.setSuffix(" min")
        self.estimate.setSpecialValueText("No estimate")
        self.estimate.valueChanged.connect(lambda v: self._set(estimate=v))
        row = QHBoxLayout()
        row.addWidget(self.priority, 1)
        row.addWidget(self.estimate, 1)
        form.addRow("Priority:", row)
        self.tag = QLineEdit()
        self.tag.setPlaceholderText("project or area")
        self.tag.textEdited.connect(lambda v: self._set(tag=v.strip().lstrip("#").replace(" ", "-")))
        form.addRow("Tag:", self.tag)

        self.steps = QListWidget()
        self.steps.setFixedHeight(104)
        self.steps.setSpacing(3)
        self.steps.itemChanged.connect(self._steps_changed)
        self.step = QLineEdit()
        self.step.setPlaceholderText("Add a step (Enter)")
        self.step.returnPressed.connect(self._add_step)
        col = QVBoxLayout()
        col.addWidget(self.steps)
        col.addWidget(self.step)
        form.addRow("Steps:", col)
        self.steps.setToolTip("Double-click to rename; clear the text to remove a step")
        self.notes = QPlainTextEdit()
        self.notes.setFixedHeight(58)
        self.notes.setPlaceholderText("Notes (only shown here, never on the screen)")
        self.notes.textChanged.connect(lambda: self._set(notes=self.notes.toPlainText()))
        form.addRow("Notes:", self.notes)
        self.show_task(None)

    def _set(self, **fields):
        if not self._filling and self.tid is not None:
            self.book.edit(self.tid, **fields)

    def _due_changed(self, *_):
        if self._filling:
            return
        self.day.setEnabled(self.has_due.isChecked())
        self.has_time.setEnabled(self.has_due.isChecked())
        self.at.setEnabled(self.has_due.isChecked() and self.has_time.isChecked())
        due = ""
        if self.has_due.isChecked():
            due = self.day.date().toString("yyyy-MM-dd") + (self.at.time().toString("THH:mm") if self.has_time.isChecked() else "")
        self._set(due=due)

    def _repeat_changed(self):
        self._set(repeat=self.repeat.currentData())
        if not self._filling and self.repeat.currentData() and not self.has_due.isChecked():
            self.has_due.setChecked(True)  # a repeat needs a day to count from

    def _steps_changed(self, *_):
        if not self._filling:
            items = [self.steps.item(i) for i in range(self.steps.count())]
            steps = [{"text": i.text().strip(), "done": i.checkState() == Qt.CheckState.Checked} for i in items if i.text().strip()]
            self._set(steps=steps)
            if len(steps) != len(items):
                QTimer.singleShot(0, lambda: self.show_task(self.tid))

    def _add_step(self):
        t = self.book.get(self.tid)
        if t and self.step.text().strip():
            self._set(steps=t["steps"] + [{"text": self.step.text().strip(), "done": False}])
            self.step.clear()
            self.show_task(self.tid)

    def show_task(self, tid):
        t = self.book.get(tid)
        self.tid = tid if t else None
        self.setEnabled(t is not None)
        self._filling = True
        try:
            t = t or {"text": "", "due": "", "repeat": "", "priority": 0, "estimate": 0, "tag": "", "steps": [], "notes": ""}
            self.text.setPlaceholderText("Pick a task to see and change its details")
            for box, value in ((self.text, t["text"]), (self.tag, t["tag"])):
                if box.text() != value:
                    box.setText(value)
            if self.notes.toPlainText() != t["notes"]:
                self.notes.setPlainText(t["notes"])
            p = parse_due(t["due"])
            when, timed = p or (datetime.now().replace(hour=17, minute=0), False)
            self.has_due.setChecked(p is not None)
            self.day.setDate(QDate(when.year, when.month, when.day))
            self.has_time.setChecked(timed)
            self.at.setTime(QTime(when.hour, when.minute) if timed or not p else QTime(17, 0))
            self.day.setEnabled(p is not None)
            self.has_time.setEnabled(p is not None)
            self.at.setEnabled(timed)
            self.repeat.setCurrentIndex(max(0, self.repeat.findData(t["repeat"])))
            self.priority.setCurrentIndex(t["priority"])
            self.estimate.setValue(t["estimate"])
            self.steps.clear()
            for s in t["steps"]:
                item = QListWidgetItem(s["text"])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEditable)
                item.setCheckState(Qt.CheckState.Checked if s["done"] else Qt.CheckState.Unchecked)
                self.steps.addItem(item)
        finally:
            self._filling = False


class TaskManager(QWidget):
    def __init__(self, mode):
        super().__init__()
        self.mode, self.book = mode, mode.book
        self._rev = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 12, 4)
        outer.setSpacing(9)
        self.progress = Progress(self.book)
        outer.addWidget(self.progress)

        row = QHBoxLayout()
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("New task, in plain words:  Send report tomorrow 5pm !! #work ~45m > draft > review")
        add = QPushButton("Add")
        self.entry.returnPressed.connect(self._add)
        add.clicked.connect(self._add)
        row.addWidget(self.entry, 1)
        row.addWidget(add)
        outer.addLayout(row)
        self.hint = QLabel()
        self.hint.setObjectName("hint")
        self.entry.textChanged.connect(self._explain)
        outer.addWidget(self.hint)
        self._explain("")

        row = QHBoxLayout()
        self.group = QButtonGroup(self)
        for i, name in enumerate(FILTERS):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setChecked(i == 0)
            self.group.addButton(b, i)
            row.addWidget(b)
        self.group.idClicked.connect(lambda _: self.refresh())
        self.tag = QComboBox()
        self.tag.setMinimumWidth(110)
        self.tag.currentIndexChanged.connect(lambda _: self.refresh())
        row.addWidget(self.tag)
        row.addStretch(1)
        self.undo = QPushButton("Undo delete")
        self.undo.clicked.connect(self.book.undo)
        self.delete = QPushButton("Delete")
        self.delete.clicked.connect(self._delete)
        self.clear = QPushButton("Clear done")
        self.clear.clicked.connect(self.book.clear_done)
        for b in (self.undo, self.delete, self.clear):
            row.addWidget(b)
        outer.addLayout(row)

        body = QHBoxLayout()
        self.list = TaskList(self.book)
        self.list.ticked.connect(self._tick)
        self.list.timed.connect(self._time)
        self.list.moved.connect(self._moved)
        self.list.currentItemChanged.connect(lambda item, _: self._select(item.data(ID) if item else None))
        self.list.installEventFilter(self)
        body.addWidget(self.list, 3)
        self.editor = Editor(self.book)
        body.addWidget(self.editor, 2)
        outer.addLayout(body)
        outer.addWidget(self._screen_box())
        outer.addStretch(1)

        mode.focus_entry = self.entry.setFocus
        timer = QTimer(self)
        timer.timeout.connect(self._poll)
        timer.start(500)
        self.refresh()

    # ------------------------------------------------------------ actions
    def _explain(self, text):
        self.hint.setText(describe(parse_entry(text)) or "Understands days, times, every week, ! to !!!, #tag, ~30m, and > for steps")

    def _add(self):
        tid = self.book.add(self.entry.text())
        if tid is None:
            return
        self.entry.clear()
        if self.group.checkedId() == FILTERS.index("Done"):
            self.group.button(0).setChecked(True)
        self.refresh(select=tid)

    def _tick(self, tid):
        t = self.book.get(tid)
        if t:
            (self.book.reopen if t["done"] else self.book.complete)(tid)
            self.refresh()

    def _time(self, tid):
        t = self.book.get(tid)
        if t and not t["done"]:
            self.book.stop() if self.book.active == tid else self.book.start(tid)
            self.refresh()

    def _delete(self):
        ids = [i.data(ID) for i in self.list.selectedItems()]
        if ids:
            self.book.delete(ids)
            self.refresh()

    def _moved(self):
        self.book.reorder(self.list.ids())
        self.refresh()

    def _select(self, tid):
        if tid != self.editor.tid:
            self.editor.show_task(tid)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and obj is self.list:
            if event.key() == Qt.Key.Key_Delete:
                self._delete()
                return True
            if event.key() == Qt.Key.Key_Space and self.list.currentItem():
                self._tick(self.list.currentItem().data(ID))
                return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------ list
    def _visible(self):
        now, which = time.time(), self.group.checkedId()
        smart = self.mode.cfg["sort"] != "manual"
        if which == 3:
            tasks = sorted((t for t in self.book.tasks if t["done"]), key=lambda t: -t["done_at"])
        else:
            tasks = self.book.open(smart, now)
            tonight = datetime.now().replace(hour=23, minute=59, second=59, microsecond=999999).timestamp()
            if which:
                tasks = [t for t in tasks if (due_ts(t) is not None and due_ts(t) <= tonight or t["doing"]) == (which == 1)]
        tag = self.tag.currentData()
        return [t for t in tasks if not tag or t["tag"] == tag]

    def refresh(self, select=None):
        self._rev = self.book.rev
        tags = [self.tag.itemData(i) for i in range(1, self.tag.count())]
        if tags != self.book.tags() or not self.tag.count():
            keep = self.tag.currentData()
            self.tag.blockSignals(True)
            self.tag.clear()
            self.tag.addItem("All tags", "")
            for t in self.book.tags():
                self.tag.addItem("#" + t, t)
            self.tag.setCurrentIndex(max(0, self.tag.findData(keep)))
            self.tag.blockSignals(False)
        want = [t["id"] for t in self._visible()]
        keep = select if select is not None else self.editor.tid
        if want != self.list.ids():
            self.list.blockSignals(True)
            scroll = self.list.verticalScrollBar().value()
            self.list.clear()
            for tid in want:
                item = QListWidgetItem()
                item.setData(ID, tid)
                self.list.addItem(item)
            if keep in want:
                self.list.setCurrentRow(want.index(keep))
            self.list.verticalScrollBar().setValue(scroll)
            self.list.blockSignals(False)
        by_hand = self.mode.cfg["sort"] == "manual" and self.group.checkedId() == 0
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove if by_hand
                                  else QAbstractItemView.DragDropMode.NoDragDrop)
        keep = keep if keep in want else None
        if keep != self.editor.tid:
            self.editor.show_task(keep)
        for i, name in enumerate(FILTERS):
            if i in (0, 3):
                n = sum(t["done"] == (i == 3) for t in self.book.tasks)
                self.group.button(i).setText(f"{name} {n}" if n else name)
        self.undo.setVisible(self.book.can_undo)
        self.clear.setEnabled(any(t["done"] for t in self.book.tasks))
        self.list.viewport().update()
        self.progress.update()

    def _poll(self):
        if not self.isVisible():
            return
        if self.book.rev != self._rev:
            self.refresh()
        elif self.book.active is not None:
            self.list.viewport().update()

    # ------------------------------------------------------------ on the screen
    def _screen_box(self):
        mode = self.mode
        box = QGroupBox("On the screen")
        row = QHBoxLayout(box)
        left, right = QFormLayout(), QFormLayout()
        row.addLayout(left, 1)
        row.addSpacing(16)
        row.addLayout(right, 1)

        def combo(form, label, key, options):
            w = QComboBox()
            for k, v in options.items():
                w.addItem(v, k)
            w.setCurrentIndex(max(0, w.findData(mode.cfg[key])))
            w.currentIndexChanged.connect(lambda: (mode.set(key, w.currentData()), self.refresh()))
            form.addRow(label, w)

        def number(form, label, key, lo, hi, suffix):
            w = QSpinBox()
            w.setRange(lo, hi)
            w.setSuffix(suffix)
            w.setValue(int(mode.cfg[key]))
            w.valueChanged.connect(lambda v: mode.set(key, v))
            form.addRow(label, w)

        def check(form, label, key):
            w = QCheckBox(label)
            w.setChecked(bool(mode.cfg[key]))
            w.toggled.connect(lambda v: mode.set(key, v))
            form.addRow("", w)

        combo(left, "View:", "view", VIEWS)
        number(left, "Rotate every:", "rotate_seconds", 5, 600, " s")
        combo(left, "Order:", "sort", {"smart": "What matters now", "manual": "By hand"})
        title = QLineEdit(mode.cfg["title"])
        title.textChanged.connect(lambda v: mode.set("title", v))
        left.addRow("Title:", title)
        combo(right, "Color:", "accent", {k: k.capitalize() for k in ACCENTS})
        combo(right, "Board and list:", "theme", {"dark": "Dark", "light": "Light"})
        number(right, "Remind before:", "lead", 0, 240, " min")
        check(right, "Remind me on the screen and desktop", "remind")
        check(right, "Show completed tasks in the list", "show_done")
        return box
