"""Reads opencode's usage from its local SQLite database. Always read-only, and only numbers and names: tokens,
timing, model and tool names, and the session's title and folder. Never message text."""
import json
import logging
import os
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .settings import config_dir
from .usage import KEEP_DAYS, Limit, day_index, day_labels, parse_ts, rates

log = logging.getLogger(__name__)

STALE_BUSY = 10 * 60      # a session "busy" for this long without any change has crashed or was killed
TOOLS_EVERY = 10          # seconds between tool counts (they need a table scan)
PRICES_URL = "https://models.dev/api.json"
PRICES_DAYS = 7
GO_USAGE_URL = "https://opencode.ai/inference/go/v1/usage"
GO_LABELS = {"rolling": "Go · 5 hours", "weekly": "Go · this week", "monthly": "Go · this month"}


def database():
    """Path of opencode's database, the most recently used one if there are several; None if there is none."""
    override = os.environ.get("OPENCODE_DB")
    if override and Path(override).is_file():
        return Path(override)
    bases = [Path(os.environ["XDG_DATA_HOME"])] if os.environ.get("XDG_DATA_HOME") else []
    bases.append(Path.home() / ".local" / "share")
    found = []
    for b in bases:
        try:
            found += [(p.stat().st_mtime, p) for p in (b / "opencode").glob("opencode*.db")]
        except OSError:
            continue
    return max(found)[1] if found else None


@dataclass
class Entry:
    """One model reply."""
    ts: float
    session: str
    model: str
    provider: str
    t_in: int = 0
    t_out: int = 0
    t_reason: int = 0
    t_cr: int = 0
    t_cw: int = 0
    cost: float = 0.0
    first: float = 0.0       # seconds until the first token
    streaming: float = 0.0   # seconds spent receiving tokens
    failed: bool = False

    @property
    def total(self):
        return self.t_in + self.t_out + self.t_reason + self.t_cr + self.t_cw


@dataclass
class OpenCodeStats:
    loaded: bool = False
    t_in: int = 0
    t_out: int = 0
    t_reason: int = 0
    t_cr: int = 0
    t_cw: int = 0
    t_msgs: int = 0
    prompts: int = 0
    sessions: int = 0
    failed: int = 0
    value: float = 0.0             # today at public API prices; what was really charged if opencode knows it
    priced: bool = False
    models: list = field(default_factory=list)   # today, or the whole week if today is empty: (name, tokens, value)
    models_week: bool = False
    tools: list = field(default_factory=list)    # today: (name, count)
    hours: list = field(default_factory=lambda: [0] * 24)
    days: list = field(default_factory=lambda: [0] * 7)
    day_names: list = field(default_factory=lambda: [""] * 7)
    rate_1m: int = 0
    out_1m: int = 0
    burn_per_min: float = 0.0
    mix_1m: tuple = (0, 0, 0, 0)
    speed: float = 0.0             # output tokens per second, recent replies
    first_token: float = 0.0       # seconds, recent replies
    context: int = 0
    model: str = ""
    last_time: float = 0.0
    working: bool = False
    working_since: float = 0.0
    project: str = ""
    title: str = ""

    @property
    def today(self):
        return self.t_in + self.t_out + self.t_reason + self.t_cr + self.t_cw

    def active(self, now):
        return self.working


# The two layouts opencode has used. Both keep the reply's details as JSON in `data`, times in ms.
_V2 = {
    "entries": """SELECT id, session_id, type, time_created, time_updated, json_extract(data, '$.model.id'),
        json_extract(data, '$.model.providerID'), json_extract(data, '$.tokens.input'),
        json_extract(data, '$.tokens.output'), json_extract(data, '$.tokens.reasoning'),
        json_extract(data, '$.tokens.cache.read'), json_extract(data, '$.tokens.cache.write'),
        json_extract(data, '$.cost'), json_extract(data, '$.time.created'), json_extract(data, '$.time.firstToken'),
        coalesce(json_extract(data, '$.time.streamed'), json_extract(data, '$.time.completed')),
        json_extract(data, '$.error') IS NOT NULL
        FROM session_message WHERE time_created >= ? AND time_updated >= ?
        AND type IN ('assistant', 'compaction', 'user')""",
    "sessions": """SELECT id, title, directory, time_updated, time_busy, time_idle, idle_outcome, parent_id
        FROM session_v2 WHERE time_updated >= ?""",
    "tools": """SELECT json_extract(data, '$.name'), count(*) FROM session_part
        WHERE type = 'tool' AND time_created >= ? GROUP BY 1 ORDER BY 2 DESC LIMIT 8""",
}
_V1 = {
    "entries": """SELECT id, session_id, json_extract(data, '$.role'), time_created, time_updated,
        json_extract(data, '$.modelID'), json_extract(data, '$.providerID'), json_extract(data, '$.tokens.input'),
        json_extract(data, '$.tokens.output'), json_extract(data, '$.tokens.reasoning'),
        json_extract(data, '$.tokens.cache.read'), json_extract(data, '$.tokens.cache.write'),
        json_extract(data, '$.cost'), json_extract(data, '$.time.created'), NULL,
        json_extract(data, '$.time.completed'), json_extract(data, '$.error') IS NOT NULL
        FROM message WHERE time_created >= ? AND time_updated >= ?""",
    "sessions": """SELECT id, title, directory, time_updated, NULL, NULL, NULL, parent_id
        FROM session WHERE time_updated >= ?""",
    "tools": """SELECT json_extract(data, '$.tool'), count(*) FROM part
        WHERE json_extract(data, '$.type') = 'tool' AND time_created >= ? GROUP BY 1 ORDER BY 2 DESC LIMIT 8""",
}


class OpenCodeStore:
    def __init__(self, path=None):
        self._fixed = path
        self.path = path
        self._db = None
        self._sql = None
        self._reset()

    def _reset(self):
        self._version = None
        self._seen = 0          # newest time_updated read so far (ms)
        self._replies = {}      # id -> Entry
        self._prompts = {}      # id -> time
        self._pending = {}      # v1 only: session -> time of a reply still being written
        self._tools, self._tools_at = [], 0.0
        self.sessions = {}      # id -> (title, folder, updated, busy, idle, outcome, parent)
        self.entries = []

    def _connect(self):
        path = self._fixed or database()
        if self._db is not None and path == self.path:
            return True
        self.close()
        self.path = path
        if path is None:
            return False
        self._reset()
        db = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=1.0,
                             check_same_thread=False, isolation_level=None)
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self._sql = _V2 if "session_message" in tables else _V1 if "message" in tables else None
        self._db = db
        return True

    def close(self):
        if self._db is not None:
            self._db.close()
        self._db = None

    def poll(self, now=None):
        """Read what changed since the last call. True if anything did."""
        now = time.time() if now is None else now
        try:
            if not self._connect() or self._sql is None:
                return False
            version = self._db.execute("PRAGMA data_version").fetchone()[0]
            if version == self._version:
                return False
            self._read(now)
            self._version = version
            return True
        except sqlite3.Error as e:
            log.debug("opencode database: %s", e)
            if not isinstance(e, sqlite3.OperationalError) or "locked" not in str(e):
                self.close()
            return False

    def _read(self, now):
        cutoff = (now - KEEP_DAYS * 86400) * 1000
        since = max(0, self._seen - 5000)  # writes a moment apart can be committed out of order
        for row in self._db.execute(self._sql["entries"], (cutoff, since)):
            self._seen = max(self._seen, row[4] or 0)
            self._take(row)
        for d in (self._replies, self._prompts):
            for k in [k for k, v in d.items() if (v.ts if isinstance(v, Entry) else v) * 1000 < cutoff]:
                del d[k]
        self.entries = sorted(self._replies.values(), key=lambda e: e.ts)
        self.sessions = {r[0]: ((r[1] or ""), Path(r[2] or "").name, *((t or 0) / 1000 for t in r[3:6]), r[6], r[7])
                         for r in self._db.execute(self._sql["sessions"], (cutoff,))}
        if now - self._tools_at >= TOOLS_EVERY:
            self._tools_at = now
            self._tools = [(str(n), int(c)) for n, c in
                           self._db.execute(self._sql["tools"], (day_index(now)[-2] * 1000,)) if n]

    def _take(self, r):
        mid, session, kind, created = r[0], r[1], r[2], (r[3] or 0) / 1000
        if kind == "user":
            self._prompts[mid] = created
            return
        if kind not in ("assistant", "compaction"):
            return
        if r[7] is None and not r[16]:  # still being written: no token counts yet
            if self._sql is _V1:
                self._pending[session] = (r[4] or 0) / 1000
            return
        self._pending.pop(session, None)
        num = [max(0, int(v)) if isinstance(v, (int, float)) else 0 for v in r[7:12]]
        begin, first, end = ((v or 0) / 1000 if isinstance(v, (int, float)) else 0 for v in r[13:16])
        self._replies[mid] = Entry(
            created, session, str(r[5] or ""), str(r[6] or ""), *num,
            cost=float(r[12]) if isinstance(r[12], (int, float)) else 0.0,
            first=max(0.0, first - begin) if first and begin else 0.0,
            streaming=max(0.0, end - (first or begin)) if end else 0.0, failed=bool(r[16]))

    # ------------------------------------------------------------ what it means
    def busy_sessions(self, now):
        """[(since, id)] of the sessions at work, longest first."""
        out = []
        for sid, (_, _, updated, busy, idle, _, _) in self.sessions.items():
            if busy and busy > idle and now - max(updated, busy) < STALE_BUSY:
                out.append((busy, sid))
        out += [(t, sid) for sid, t in self._pending.items() if now - t < 120]
        return sorted(out)

    def stats(self, now, prices=None):
        s = OpenCodeStats(loaded=self.path is not None and self._db is not None, day_names=day_labels(now))
        bounds = day_index(now)
        midnight = bounds[-2]
        today, week = {}, {}
        sessions = set()
        for e in self.entries:
            n = e.total
            for i in range(7):
                if bounds[i] <= e.ts < bounds[i + 1]:
                    s.days[i] += n
                    break
            value, known = price(e, prices)
            for bucket, wanted in ((week, True), (today, e.ts >= midnight)):
                if wanted and n:
                    m = bucket.setdefault(e.model, [0, 0.0])
                    m[0] += n
                    m[1] += value
            if e.ts < midnight:
                continue
            s.t_in, s.t_out, s.t_reason = s.t_in + e.t_in, s.t_out + e.t_out, s.t_reason + e.t_reason
            s.t_cr, s.t_cw = s.t_cr + e.t_cr, s.t_cw + e.t_cw
            s.t_msgs += 1
            s.failed += e.failed
            s.value += value
            s.priced = s.priced or known
            s.hours[time.localtime(e.ts).tm_hour] += n
            sessions.add(e.session)
        s.prompts = sum(1 for t in self._prompts.values() if t >= midnight)
        s.sessions = len(sessions)
        s.models_week = not today
        s.models = sorted(((m, v[0], v[1]) for m, v in (today or week).items()), key=lambda x: -x[1])
        s.tools = self._tools
        s.rate_1m, s.out_1m, s.burn_per_min, s.mix_1m = rates(
            [(e.ts, e.t_in, e.t_out + e.t_reason, e.t_cw, e.t_cr) for e in self.entries[-400:]], now)
        recent = [e for e in self.entries[-40:] if e.streaming > 0.3 and e.t_out + e.t_reason > 0][-12:]
        if recent:
            s.speed = sum(e.t_out + e.t_reason for e in recent) / sum(e.streaming for e in recent)
            waits = sorted(e.first for e in recent if e.first > 0)
            s.first_token = waits[len(waits) // 2] if waits else 0.0
        if self.entries:
            e = self.entries[-1]
            s.last_time, s.model, s.context = e.ts, e.model, e.t_in + e.t_cr + e.t_cw
        busy = self.busy_sessions(now)
        if busy:
            s.working, s.working_since = True, busy[0][0]
            sid = busy[-1][1]
        else:
            sid = self.entries[-1].session if self.entries else None
        if sid in self.sessions:
            s.title, s.project = self.sessions[sid][:2]
        return s

    def run_tokens(self, sid, since):
        return sum(e.total for e in self.entries if e.session == sid and e.ts >= since)


# ---------------------------------------------------------------- prices
def price(e, prices):
    """(dollars, known) for one reply: what opencode recorded, or else the public price of the model. Free variants
    count at the price of the paid model, since the point is what the work would have cost."""
    if e.cost > 0:
        return e.cost, True
    if not prices:
        return 0.0, False
    name = e.model[:-5] if e.model.endswith("-free") else e.model
    p = prices.get(f"{e.provider}/{name}") or prices.get(f"opencode/{name}") or prices.get(name)
    if not p:
        return 0.0, False
    return (e.t_in * p[0] + (e.t_out + e.t_reason) * p[1] + e.t_cr * p[2] + e.t_cw * p[3]) / 1e6, True


def shrink_prices(data):
    """models.dev's 7 MB list reduced to {provider/model: [input, output, cache read, cache write]} per 1M tokens."""
    out = {}
    for pid, provider in data.items():
        models = provider.get("models") if isinstance(provider, dict) else None
        for mid, m in (models or {}).items():
            c = m.get("cost") if isinstance(m, dict) else None
            if not isinstance(c, dict):
                continue
            try:
                p = [float(c.get("input") or 0), float(c.get("output") or 0),
                     float(c.get("cache_read") or c.get("input") or 0), float(c.get("cache_write") or c.get("input") or 0)]
            except (TypeError, ValueError):
                continue
            if any(p):
                out[f"{pid}/{mid}"] = p
                if pid in ("anthropic", "openai", "google", "deepseek", "opencode"):
                    out.setdefault(mid, p)
    return out


class Prices:
    """Public model prices, fetched once a week in the background and kept in the config folder."""

    def __init__(self):
        self.table = {}
        self.file = config_dir() / "model-prices.json"
        self._next = 0.0

    def refresh(self, now):
        if now < self._next:
            return
        self._next = now + 6 * 3600
        try:
            if not self.table and self.file.exists():
                self.table = json.loads(self.file.read_text(encoding="utf-8"))
            if self.file.exists() and now - self.file.stat().st_mtime < PRICES_DAYS * 86400:
                return
        except (OSError, ValueError):
            pass
        import urllib.request
        try:
            req = urllib.request.Request(PRICES_URL, headers={"User-Agent": "turmo-screen"})
            with urllib.request.urlopen(req, timeout=30) as r:
                table = shrink_prices(json.loads(r.read().decode("utf-8")))
            if table:
                self.table = table
                self.file.parent.mkdir(parents=True, exist_ok=True)
                self.file.write_text(json.dumps(table), encoding="utf-8")
        except Exception as e:
            log.info("no model prices: %s", e)


# ---------------------------------------------------------------- OpenCode Go limits (only if turned on)
def _go_key(path):
    """The key for opencode.ai: from the environment, or opencode's own login. Never stored, logged or renewed."""
    if os.environ.get("OPENCODE_API_KEY"):
        return os.environ["OPENCODE_API_KEY"]
    if path is None:
        return None
    db = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=1.0)
    try:
        rows = db.execute("SELECT value FROM credential WHERE integration_id IN ('opencode-go', 'opencode') "
                          "ORDER BY active DESC, integration_id DESC").fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        db.close()
    for (value,) in rows:
        try:
            c = json.loads(value)
        except (TypeError, ValueError):
            continue
        if not isinstance(c, dict):
            continue
        expires = c.get("expires")
        if c.get("access") and (not expires or expires / (1000 if expires > 1e11 else 1) > time.time()):
            return c["access"]
        if c.get("key"):
            return c["key"]
    return None


def fetch_go_limits(path, timeout=10):
    """(limits, status, retry_after_seconds), like usage.fetch_limits."""
    import urllib.error
    import urllib.request
    try:
        key = _go_key(path)
    except Exception:
        key = None
    if not key:
        return [], "No valid opencode login found; open opencode once, or set OPENCODE_API_KEY", 0
    req = urllib.request.Request(GO_USAGE_URL, headers={"Authorization": f"Bearer {key}", "Accept": "application/json",
                                                        "User-Agent": "turmo-screen"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        text = {401: "Login not accepted by opencode.ai", 403: "No active OpenCode Go plan on this login"}
        return [], text.get(e.code, f"opencode.ai answered with error {e.code}"), 0
    except Exception as e:
        return [], f"Offline ({type(e).__name__})", 0
    limits = []
    usage = data.get("usage") if isinstance(data, dict) else None
    for k, label in GO_LABELS.items():
        m = usage.get(k) if isinstance(usage, dict) else None
        if isinstance(m, dict) and isinstance(m.get("percent"), (int, float)):
            limits.append(Limit(k, label, float(m["percent"]), parse_ts(m.get("resetsAt") or "") or 0.0))
    return limits, ("OK" if limits else "No limit data returned"), 0


# ---------------------------------------------------------------- background
class OpenCodeWatcher:
    """Keeps fresh stats, and notices when a session finishes its work."""

    def __init__(self, interval=1.0, path=None):
        self.interval = interval
        self.store = OpenCodeStore(path)
        self.prices = Prices()
        self.use_prices = True
        self.stats = OpenCodeStats()
        self._finished = []
        self._was_busy = {}
        self._computed = 0.0
        self._thread = None
        self._stop = threading.Event()

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="opencode", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()

    def step(self, now):
        changed = self.store.poll(now)
        self._notice_finished(now)
        # Rates fade as time passes, so recompute now and then even if nothing is written.
        if changed or now - self._computed >= 5 or now < self._computed:
            self._computed = now
            self.stats = self.store.stats(now, self.prices.table if self.use_prices else None)

    def _notice_finished(self, now):
        busy = {sid: since for since, sid in self.store.busy_sessions(now)}
        for sid, since in self._was_busy.items():
            if sid in busy or sid not in self.store.sessions:
                continue
            title, folder, _, _, idle, outcome, parent = self.store.sessions[sid]
            if parent or outcome == "interrupted":
                continue  # a helper of another session, or stopped by the user
            self._finished.append((max(0.0, (idle or now) - since), outcome != "failed", folder,
                                   self.store.run_tokens(sid, since)))
        self._was_busy = busy

    def take_finished(self):
        out, self._finished = self._finished, []
        return out

    def _run(self):
        while not self._stop.is_set():
            now = time.time()
            try:
                self.step(now)
            except Exception:
                log.exception("opencode tracker")
            if self.use_prices:
                self.prices.refresh(now)
            self._stop.wait(self.interval)

