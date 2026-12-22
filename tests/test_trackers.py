from tests.home import HOME  # noqa: I001
import json
import sqlite3
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from turmoscreen import opencode as oc
from turmoscreen import usage

NOW = datetime.now().replace(hour=15, minute=0, second=0, microsecond=0).timestamp()
MS = 1000


class Db:
    """A small opencode database in the layout of version 2."""

    def __init__(self, name):
        self.path = Path(HOME) / name
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT, type TEXT, seq INTEGER, "
                        "time_created INTEGER, time_updated INTEGER, data TEXT)")
        self.db.execute("CREATE TABLE session_part (id TEXT, type TEXT, time_created INTEGER, data TEXT)")
        self.db.execute("CREATE TABLE session_v2 (id TEXT PRIMARY KEY, title TEXT, directory TEXT, time_updated INTEGER,"
                        " time_busy INTEGER, time_idle INTEGER, idle_outcome TEXT, parent_id TEXT)")

    def message(self, mid, ts, kind="assistant", tokens=None, model="big-one", session="s1", updated=None, **more):
        t = int(ts * MS)
        data = {"time": {"created": t, "firstToken": t + 2000, "streamed": t + 12000}, "cost": 0,
                "model": {"id": model, "providerID": "acme"}, **more}
        if tokens:
            data["tokens"] = dict(zip(("input", "output", "reasoning"), tokens[:3]),
                                  cache={"read": tokens[3], "write": tokens[4]})
        self.db.execute("INSERT OR REPLACE INTO session_message VALUES (?,?,?,0,?,?,?)",
                        (mid, session, kind, t, int((updated or ts) * MS), json.dumps(data)))

    def session(self, sid="s1", busy=None, idle=None, outcome=None, updated=NOW, parent=None):
        ms = [None if v is None else int(v * MS) for v in (updated, busy, idle)]
        self.db.execute("INSERT OR REPLACE INTO session_v2 VALUES (?,?,?,?,?,?,?,?)",
                        (sid, "A title", "/work/project-x", *ms, outcome, parent))


class OpenCode(unittest.TestCase):
    def test_totals(self):
        d = Db("a.db")
        d.session()
        d.message("m1", NOW - 30, tokens=(100, 20, 5, 1000, 7))
        d.message("m2", NOW - 86400, tokens=(50, 0, 0, 0, 0), model="small-one")
        d.message("m3", NOW - 20)                                 # still being written: no tokens yet
        d.message("m4", NOW - 10, error={"name": "x"})
        d.message("u1", NOW - 40, kind="user")
        d.db.execute("INSERT INTO session_part VALUES ('p1','tool',?,?)", (int(NOW * MS), '{"name":"shell"}'))
        st = oc.OpenCodeStore(d.path)
        self.assertTrue(st.poll(NOW))
        s = st.stats(NOW, {"acme/big-one": [1.0, 2.0, 0.1, 1.0]})
        self.assertEqual((s.t_in, s.t_out, s.t_reason, s.t_cr, s.t_cw), (100, 20, 5, 1000, 7))
        self.assertEqual((s.today, s.days[-1], s.days[-2]), (1132, 1132, 50))
        self.assertEqual((s.t_msgs, s.failed, s.prompts, s.sessions), (2, 1, 1, 1))
        self.assertEqual(s.models[0][:2], ("big-one", 1132))
        self.assertAlmostEqual(s.value, (100 + 25 * 2 + 1000 * 0.1 + 7) / 1e6)
        self.assertEqual(s.tools, [("shell", 1)])
        self.assertAlmostEqual(s.speed, 2.5)
        self.assertAlmostEqual(s.first_token, 2.0)
        self.assertEqual(s.rate_1m, 1132)

        self.assertFalse(st.poll(NOW), "nothing was written since")
        d.message("m3", NOW - 20, tokens=(1, 1, 0, 0, 0), updated=NOW)         # the reply got finished
        self.assertTrue(st.poll(NOW))
        self.assertEqual(st.stats(NOW).today, 1134)

    def test_finished_runs(self):
        d = Db("b.db")
        w = oc.OpenCodeWatcher(path=d.path)
        d.session(busy=NOW - 90, updated=NOW)
        d.session("helper", busy=NOW - 80, updated=NOW, parent="s1")
        d.message("m1", NOW - 50, tokens=(10, 5, 0, 0, 0))
        w.step(NOW)
        self.assertTrue(w.stats.working)
        self.assertEqual(w.take_finished(), [])
        d.session(busy=NOW - 90, idle=NOW + 5, outcome="succeeded", updated=NOW + 5)
        d.session("helper", busy=NOW - 80, idle=NOW + 4, outcome="succeeded", updated=NOW + 5, parent="s1")
        w.step(NOW + 6)
        self.assertFalse(w.stats.working)
        self.assertEqual(w.take_finished(), [(95.0, True, "project-x", 15)])
        self.assertEqual(w.take_finished(), [])
        d.session(busy=NOW + 10, updated=NOW + 10)
        w.step(NOW + 11)
        d.session(busy=NOW + 10, idle=NOW + 40, outcome="interrupted", updated=NOW + 40)
        w.step(NOW + 41)
        self.assertEqual(w.take_finished(), [], "stopped by the user: no announcement")

    def test_crashed_session_is_not_busy_forever(self):
        d = Db("c.db")
        d.session(busy=NOW - 5000, updated=NOW - 4000)
        st = oc.OpenCodeStore(d.path)
        st.poll(NOW)
        self.assertEqual(st.busy_sessions(NOW), [])

    def test_no_database_and_odd_ones(self):
        self.assertIsNone(oc.database())
        w = oc.OpenCodeWatcher()
        w.step(NOW)
        self.assertFalse(w.stats.loaded)
        for name, content in (("junk.db", b"not a database" * 90), ("empty.db", b"")):
            p = Path(HOME) / name
            p.write_bytes(content)
            st = oc.OpenCodeStore(p)
            self.assertFalse(st.poll(NOW))
            self.assertEqual(st.stats(NOW).today, 0)

    def test_older_layout(self):
        p = Path(HOME) / "v1.db"
        db = sqlite3.connect(p, isolation_level=None)
        db.execute("CREATE TABLE message (id TEXT, session_id TEXT, time_created INTEGER, time_updated INTEGER, data TEXT)")
        db.execute("CREATE TABLE part (id TEXT, time_created INTEGER, data TEXT)")
        db.execute("CREATE TABLE session (id TEXT, title TEXT, directory TEXT, time_updated INTEGER, parent_id TEXT)")
        t = int(NOW * MS)
        data = {"role": "assistant", "modelID": "m", "providerID": "p", "cost": 0.5, "time": {"created": t, "completed": t},
                "tokens": {"input": 3, "output": 4, "reasoning": 0, "cache": {"read": 0, "write": 0}}}
        db.execute("INSERT INTO message VALUES ('a','s',?,?,?)", (t, t, json.dumps(data)))
        st = oc.OpenCodeStore(p)
        self.assertTrue(st.poll(NOW))
        s = st.stats(NOW)
        self.assertEqual((s.today, s.value, s.priced), (7, 0.5, True))

    def test_the_database_is_never_written(self):
        d = Db("ro.db")
        st = oc.OpenCodeStore(d.path)
        st.poll(NOW)
        with self.assertRaises(sqlite3.OperationalError):
            st._db.execute("DELETE FROM session_message")

    def test_prices(self):
        table = oc.shrink_prices({"acme": {"models": {"x": {"cost": {"input": 1, "output": 2}}, "free": {"cost": {}},
                                                      "odd": {"cost": "?"}}}, "bad": None})
        self.assertEqual(table, {"acme/x": [1.0, 2.0, 1.0, 1.0]})
        e = oc.Entry(0, "s", "x-free", "acme", t_in=1_000_000)
        self.assertEqual(oc.price(e, table), (1.0, True))
        self.assertEqual(oc.price(oc.Entry(0, "s", "unknown", "acme", t_in=9), table), (0.0, False))


class Claude(unittest.TestCase):
    def line(self, mid, ts, stop, tokens=10, **more):
        when = datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")
        return json.dumps({"type": "assistant", "timestamp": when, "cwd": "/work/thing", **more, "message": {
            "id": mid, "model": "claude-x", "stop_reason": stop, "usage": {"input_tokens": tokens}}}) + "\n"

    def test_finished_runs(self):
        folder = Path(HOME) / "projects"
        folder.mkdir()
        f, now = folder / "t.jsonl", time.time()
        f.write_text(self.line("old", now - 9000, "tool_use")            # interrupted hours ago
                     + self.line("a", now - 40, "tool_use") + self.line("side", now - 30, "end_turn", isSidechain=True)
                     + self.line("b", now - 5, "end_turn") + self.line("b", now - 5, "end_turn"))
        st = usage.UsageStore([folder])
        st.poll()
        self.assertEqual([(round(s), name, n) for s, name, n in st.finished], [(35, "thing", 20)])
        s = usage.compute(st.entries, now)
        self.assertEqual(s.rate_1m, 30)
        self.assertEqual(sum(s.days), 40)
        self.assertTrue(s.active(now))
