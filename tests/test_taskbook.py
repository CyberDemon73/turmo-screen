from tests.home import HOME  # noqa: F401,I001
import unittest
from datetime import datetime

from turmoscreen import taskbook as tb

NOW = datetime(2026, 12, 22, 14, 30).timestamp()  # a Tuesday


def book(tasks=(), **cfg):
    c = {"tasks": list(tasks), "history": {}, "xp": 0, **cfg}
    return tb.TaskBook(c, c.__setitem__)


class Entry(unittest.TestCase):
    def check(self, line, **want):
        got = tb.parse_entry(line, NOW)
        got["steps"] = [s["text"] for s in got.get("steps", [])]
        for k, v in {"steps": [], **want}.items():
            self.assertEqual(got.get(k), v, f"{k} of {line!r}: {got}")
        self.assertEqual({k for k in got if got[k]}, {k for k, v in want.items() if v}, line)

    def test_lines(self):
        c = self.check
        c("Buy milk", text="Buy milk")
        c("Send report tomorrow 5pm !! #work ~45m", text="Send report", due="2026-12-23T17:00", priority=2, tag="work", estimate=45)
        c("Call mom tonight", text="Call mom", due="2026-12-22T20:00")
        c("Standup every weekday at 9:30", text="Standup", due="2026-12-22T09:30", repeat="weekdays")
        c("Rent every month !!!", text="Rent", due="2026-12-22", repeat="monthly", priority=3, day=22)
        c("Gym every friday 7am", text="Gym", due="2026-12-25T07:00", repeat="weekly")
        c("Review PR on tue", text="Review PR", due="2026-12-29")
        c("Ship it by friday", text="Ship it", due="2026-12-25")
        c("Pay invoice 5 jan", text="Pay invoice", due="2027-01-05")
        c("Tax 2027-04-01 ~1.5h", text="Tax", due="2027-04-01", estimate=90)
        c("Tea in 20 min", text="Tea", due="2026-12-22T14:50")
        c("Sync at 9", text="Sync", due="2026-12-23T09:00")
        c("Trip > pack bags > buy tickets", text="Trip", steps=["pack bags", "buy tickets"])

    def test_ordinary_words_stay_in_the_title(self):
        c = self.check
        c("Buy sun cream", text="Buy sun cream")
        c("Fix bug #", text="Fix bug #")
        c("Review pull request #42 #work", text="Review pull request #42", tag="work")
        c("Order 12 eggs", text="Order 12 eggs")
        c("Check port 8080!", text="Check port 8080!")
        c("Meet 31 feb", text="Meet 31 feb")
        c("Read at 27:80", text="Read at 27:80")
        c("Tomorrow", text="Tomorrow")
        self.assertEqual(tb.parse_entry("   "), {})
        self.assertIn("tomorrow at 17:00", tb.describe(tb.parse_entry("x tomorrow 17:00", NOW), NOW))


class Dates(unittest.TestCase):
    def due(self, due, **more):
        return tb.due_text({"due": due, **more}, NOW)

    def test_words(self):
        self.assertEqual(self.due(""), ("", False))
        self.assertEqual(self.due("2026-12-22"), ("today", False))
        self.assertEqual(self.due("2026-12-22T14:45"), ("in 15 min", False))
        self.assertEqual(self.due("2026-12-22T16:45"), ("in 2h 15m", False))
        self.assertEqual(self.due("2026-12-22T14:10"), ("20 min late", True))
        self.assertEqual(self.due("2026-12-20"), ("2d late", True))
        self.assertEqual(self.due("2026-12-21"), ("1d late", True))
        self.assertEqual(self.due("2026-12-23T08:00"), ("tomorrow 08:00", False))
        self.assertEqual(self.due("2027-02-01"), ("1 Feb", False))

    def test_repeats(self):
        def nxt(due, repeat, day=0):
            return tb.next_due({"due": due, "repeat": repeat, "day": day}, NOW)
        self.assertEqual(nxt("2026-12-22T09:00", "daily"), "2026-12-23T09:00")
        self.assertEqual(nxt("2026-11-01", "daily"), "2026-12-23", "missed days are not piled up")
        self.assertEqual(nxt("2026-12-25", "weekdays"), "2026-12-28")
        self.assertEqual(nxt("2026-12-22", "weekly"), "2026-12-29")
        self.assertEqual(nxt("2027-01-31", "monthly", 31), "2027-02-28")
        self.assertEqual(nxt("2027-02-28", "monthly", 31), "2027-03-31", "the 31st comes back after February")


class Book(unittest.TestCase):
    def test_old_and_damaged_files(self):
        b = book([{"id": 1, "text": "a", "done": True}, {"id": 1, "text": "same id"}, {"text": 5}, "x", None, {"text": " "},
                  {"id": "z", "text": "b", "priority": "high", "due": "soon", "steps": [{"text": "s"}, 4], "repeat": "x",
                   "spent": float("nan")}], history={"2026-12-22": "x", "2026-12-21": [1, 10]})
        self.assertEqual([t["text"] for t in b.tasks], ["a", "same id", "b"])
        self.assertEqual(len({t["id"] for t in b.tasks}), 3)
        self.assertEqual((b.tasks[2]["priority"], b.tasks[2]["due"], b.tasks[2]["spent"]), (0, "", 0))
        self.assertEqual(b.cfg["history"], {"2026-12-21": [1, 10]})
        self.assertEqual(len(b.done_today()), 1)

    def test_what_comes_first(self):
        b = book()
        for line in ("someday", "important !!!", "due friday friday", "due soon today 18:00", "late 2027-01-01"):
            b.add(line, NOW)
        b.edit(b.tasks[4]["id"], due="2026-12-20")
        names = [t["text"] for t in b.open(now=NOW)]
        self.assertEqual(names, ["late", "due soon", "due friday", "important", "someday"])
        b.start(b.tasks[0]["id"], NOW)
        self.assertEqual(b.open(now=NOW)[0]["text"], "someday")
        self.assertEqual([t["text"] for t in b.open(smart=False)][0], "someday")

    def test_points_streak_and_reopen(self):
        b = book(history={"2026-12-21": [2, 20], "2026-12-20": [1, 10], "2026-12-18": [1, 10]})
        self.assertEqual(b.streak(NOW), 2)
        tid = b.add("Big one today !!! ~60m", NOW)
        b.complete(tid, NOW)
        b.complete(tid, NOW)
        self.assertEqual((b.cfg["xp"], b.count_today(NOW), b.streak(NOW)), (36, 1, 3))
        self.assertEqual(len(b.take_launches()), 1)
        b.reopen(tid)
        self.assertEqual((b.cfg["xp"], b.count_today(NOW), b.get(tid)["done"]), (0, 0, False))

    def test_repeating_task_stays(self):
        b = book()
        tid = b.add("Water plants every day > fill can", NOW)
        b.toggle_step(tid, 0)
        b.complete(tid, NOW)
        t = b.get(tid)
        self.assertEqual((t["done"], t["due"], t["steps"][0]["done"]), (False, "2026-12-23", False))
        self.assertEqual(b.count_today(NOW), 1)

    def test_timer(self):
        b = book()
        tid, other = b.add("Write ~1m", NOW), b.add("Other", NOW)
        b.start(tid, NOW)
        notices = [n for s in range(1, 91) for n in b.tick(NOW + s)]
        self.assertEqual([n[0] for n in notices], ["time"])
        self.assertAlmostEqual(b.spent(b.get(tid), NOW + 90), 90)
        b.tick(NOW + 9000)  # the computer slept
        self.assertAlmostEqual(b.spent(b.get(tid), NOW + 9000), 90)
        b.start(other, NOW + 9010)
        self.assertAlmostEqual(b.get(tid)["spent"], 100)
        self.assertTrue(b.get(tid)["doing"] and b.active == other)
        b.delete([other])
        self.assertIsNone(b.active)

    def test_reminders_come_once(self):
        b = book()
        tid = b.add("Call 15:00", NOW)
        self.assertEqual(b.tick(NOW, lead=10), [])
        self.assertEqual(b.tick(NOW + 1230, lead=10), [("due", "Call", "Due in 10 min")])
        self.assertEqual(b.tick(NOW + 1240, lead=10), [])
        b.edit(tid, due="2026-12-22T16:00")
        self.assertEqual(len(b.tick(NOW + 4900, lead=10)), 1)
        b.add("Old", NOW)
        b.edit(b.tasks[1]["id"], due="2026-12-20T10:00")
        self.assertEqual(b.tick(NOW + 5000), [], "days late: shown on the list, not announced")

    def test_undo_and_order(self):
        b = book()
        ids = [b.add(n, NOW) for n in "abcd"]
        b.delete([ids[1], ids[2]])
        b.edit(ids[0], text="A")
        b.undo()
        self.assertEqual([t["text"] for t in b.tasks], ["A", "b", "c", "d"])
        b.reorder([ids[3], ids[0]])
        self.assertEqual([t["text"] for t in b.tasks], ["d", "b", "c", "A"])

    def test_levels(self):
        self.assertEqual([tb.level_of(x)[0] for x in (0, 99, 100, 299, 300, 600)], [1, 1, 2, 2, 3, 4])
        b = book(xp=95)
        b.complete(b.add("x", NOW), NOW)
        self.assertEqual(b.tick(NOW)[0][1], "Level 2")
