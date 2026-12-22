"""Reads Claude Code token usage from its local transcripts (~/.claude/projects/**/*.jsonl)."""
import bisect
import json
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path


def default_roots():
    cands = []
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        cands += [Path(p) / "projects" for p in env.split(os.pathsep) if p]
    cands.append(Path.home() / ".claude" / "projects")
    cands.append(Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "claude" / "projects")
    seen, out = set(), []
    for c in cands:
        if c.is_dir() and c.resolve() not in seen:
            seen.add(c.resolve())
            out.append(c)
    return out


def parse_ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def day_index(now):
    """The 8 midnights around the last 7 days: day i runs from [i] to [i + 1], today is the last one."""
    today = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return [(today + timedelta(days=i)).timestamp() for i in range(-6, 2)]


def day_labels(now):
    today = datetime.fromtimestamp(now).date()
    return [(today - timedelta(days=6 - i)).strftime("%a")[:2] for i in range(7)]


def rates(rows, now):
    """(tokens and output in the last minute, average per minute over 15, their mix) of the newest rows, each
    (time, in, out, cache write, cache read)."""
    last = [r for r in rows if r[0] >= now - 60]
    recent = [r for r in rows if r[0] >= now - 900]
    mix = tuple(sum(r[i] for r in recent) for i in range(1, 5))
    return sum(sum(r[1:5]) for r in last), sum(r[2] for r in last), sum(mix) / 15.0, mix


RUN_GAP = 30 * 60  # seconds without a word after which a run counts as over
KEEP_DAYS = 8           # the screens show at most the last 7 days
RESCAN_SECONDS = 15     # how often to look for new or newly active transcripts
HOT_SECONDS = 15 * 60   # transcripts written this recently are re-read on every poll


class UsageStore:
    def __init__(self, roots=None):
        self.roots = roots if roots is not None else default_roots()
        self._offsets = {}
        self._by_id = {}
        self._recent = []     # transcripts new enough to matter, from the last scan
        self._hot = []        # the ones being written right now
        self._next_scan = 0.0
        self._cutoff = 0.0
        self._runs = {}       # transcript -> [start, tokens, last message id, last time]
        self._ended = {}      # transcript -> id of the message that ended the last run
        self.finished = []    # (seconds, folder, tokens) of runs that just ended
        self.entries = []  # sorted list of (ts, in, out, cache_write, cache_read, model)

    def _scan(self, now):
        """Find transcripts touched within KEEP_DAYS; older files cannot hold anything still shown."""
        recent, hot = [], []
        for root in self.roots:
            try:
                for f in root.rglob("*.jsonl"):
                    try:
                        mtime = f.stat().st_mtime
                    except OSError:
                        continue
                    if mtime >= self._cutoff:
                        recent.append(f)
                        if mtime >= now - HOT_SECONDS:
                            hot.append(f)
            except OSError:
                continue
        self._recent, self._hot = recent, hot
        keep = set(recent)
        self._offsets = {f: off for f, off in self._offsets.items() if f in keep}

    def _read(self, f):
        try:
            size = f.stat().st_size
        except OSError:
            return False
        off = self._offsets.get(f, 0)
        if size < off:
            off = 0
        if size == off:
            return False
        try:
            with open(f, "rb") as fh:
                fh.seek(off)
                data = fh.read(size - off)
        except OSError:
            return False
        last = data.rfind(b"\n")
        if last < 0:
            return False
        self._offsets[f] = off + last + 1
        changed = False
        for line in data[:last].split(b"\n"):
            if b'"usage"' in line and b'"assistant"' in line and self._line(line, f):
                changed = True
        return changed

    def poll(self, now=None):
        now = time.time() if now is None else now
        self._cutoff = now - KEEP_DAYS * 86400
        full = now >= self._next_scan or now < self._next_scan - RESCAN_SECONDS  # also after a clock jump back
        if full:
            self._next_scan = now + RESCAN_SECONDS
            self._scan(now)
        changed = False
        for f in (self._recent if full else self._hot):
            if self._read(f):
                changed = True
        if full:
            old = [mid for mid, e in self._by_id.items() if e[0] < self._cutoff]
            for mid in old:
                del self._by_id[mid]
            changed = changed or bool(old)
        if changed:
            self.entries = sorted(self._by_id.values())
        return changed

    def _follow(self, f, obj, msg, mid, ts, total):
        """Notice when Claude hands back to the user (stop reason "end_turn") and how long it had worked."""
        if obj.get("isSidechain") or mid == self._ended.get(f):  # a message can take several lines
            return
        run = self._runs.get(f)
        if run is None or ts - run[3] > RUN_GAP:  # a long silence: the earlier run was interrupted
            run = self._runs[f] = [ts, 0, None, ts]
        run[3] = ts
        if mid != run[2]:
            run[1] += total
            run[2] = mid
        if msg.get("stop_reason") == "end_turn":
            if ts > time.time() - 60:  # not when reading history
                self.finished.append((ts - run[0], Path(str(obj.get("cwd") or "")).name, run[1]))
            del self._runs[f]
            self._ended[f] = mid

    def _line(self, line, f=None):
        try:
            obj = json.loads(line)
        except ValueError:
            return False
        if not isinstance(obj, dict) or obj.get("type") != "assistant":
            return False
        msg = obj.get("message")
        if not isinstance(msg, dict):
            return False
        usage = msg.get("usage")
        mid = msg.get("id")
        model = msg.get("model") or ""
        if not isinstance(usage, dict) or not mid or model == "<synthetic>":
            return False
        ts = parse_ts(obj.get("timestamp", ""))
        if ts is None or ts < self._cutoff:
            return False
        try:
            e = (ts, int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0),
                 int(usage.get("cache_creation_input_tokens") or 0), int(usage.get("cache_read_input_tokens") or 0),
                 str(model))
        except (TypeError, ValueError):
            return False
        if f is not None:
            self._follow(f, obj, msg, mid, ts, sum(e[1:5]))
        prev = self._by_id.get(mid)
        if prev is not None and sum(prev[1:5]) >= sum(e[1:5]):
            return False
        self._by_id[mid] = e
        return True


@dataclass
class Stats:
    t_in: int = 0
    t_out: int = 0
    t_cw: int = 0
    t_cr: int = 0
    t_msgs: int = 0
    block_tokens: int = 0
    block_end: float = 0.0
    block_active: bool = False
    burn_per_min: float = 0.0      # 15-minute average
    rate_1m: int = 0               # tokens in the last 60 seconds
    out_1m: int = 0                # output tokens in the last 60 seconds
    mix_1m: tuple = (0, 0, 0, 0)   # (in, out, cache_write, cache_read) over the last 15 minutes
    last_context: int = 0
    model: str = ""
    last_time: float = 0.0
    days: list = field(default_factory=lambda: [0] * 7)
    day_names: list = field(default_factory=lambda: [""] * 7)
    loaded: bool = False
    models: list = field(default_factory=list)   # today: (name, tokens), biggest first

    @property
    def today(self):
        return self.t_in + self.t_out + self.t_cw + self.t_cr

    def active(self, now):
        return self.last_time > 0 and now - self.last_time < 45


def compute(entries, now):
    s = Stats(loaded=True, day_names=day_labels(now))
    bounds = day_index(now)
    midnight = bounds[-2]
    block_start = None
    last = 0.0
    bt = 0
    day = 0
    for e in entries:
        ts = e[0]
        total = e[1] + e[2] + e[3] + e[4]
        while day < 7 and ts >= bounds[day + 1]:
            day += 1
        if day < 7 and ts >= bounds[day]:
            s.days[day] += total
        if midnight <= ts < bounds[-1]:
            s.t_in += e[1]
            s.t_out += e[2]
            s.t_cw += e[3]
            s.t_cr += e[4]
            s.t_msgs += 1
        if block_start is None or ts >= block_start + 5 * 3600 or ts - last >= 5 * 3600:
            block_start = ts - ts % 3600  # floor to the UTC hour
            bt = 0
        bt += total
        last = ts
    if entries:
        ts, i, o, cw, cr, model = entries[-1]
        s.last_time = ts
        s.last_context = i + cw + cr
        s.model = model
        models = {}
        for e in entries[bisect.bisect_left(entries, (midnight,)):]:
            models[e[5]] = models.get(e[5], 0) + sum(e[1:5])
        s.models = sorted(models.items(), key=lambda m: -m[1])
    if block_start is not None and now < block_start + 5 * 3600:
        s.block_active = True
        s.block_tokens = bt
        s.block_end = block_start + 5 * 3600
    s.rate_1m, s.out_1m, s.burn_per_min, s.mix_1m = rates(entries[bisect.bisect_left(entries, (now - 900,)):], now)
    return s


# ---------------------------------------------------------------- plan limits
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
LIMIT_LABELS = {
    "five_hour": "5-hour session",
    "seven_day": "Weekly · all models",
    "seven_day_opus": "Weekly · Opus",
    "seven_day_sonnet": "Weekly · Sonnet",
}


@dataclass
class Limit:
    key: str
    label: str
    percent: float
    resets_at: float  # epoch seconds, 0 if unknown


def _read_oauth():
    """Claude Code's own login (same source as its /usage screen). Returns (token, expires_epoch) or None."""
    import subprocess
    import sys
    raw = None
    if sys.platform == "darwin":
        try:
            raw = subprocess.run(["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                                 capture_output=True, text=True, timeout=5).stdout.strip() or None
        except Exception:
            raw = None
    if raw is None:
        bases = [Path(p) for p in os.environ.get("CLAUDE_CONFIG_DIR", "").split(os.pathsep) if p]
        bases.append(Path.home() / ".claude")
        for base in bases:
            p = base / ".credentials.json"
            if p.is_file():
                raw = p.read_text(encoding="utf-8")
                break
    if not raw:
        return None
    try:
        oauth = json.loads(raw).get("claudeAiOauth") or {}
    except (ValueError, TypeError):
        return None
    token = oauth.get("accessToken")
    if not token:
        return None
    try:
        expires = float(oauth.get("expiresAt") or 0) / 1000
    except (ValueError, TypeError):
        expires = 0
    return token, expires


def fmt_wait(sec):
    return f"{sec // 60} min" if sec >= 120 else f"{sec} s"


def fetch_limits(timeout=10):
    """Returns (limits, status, retry_after_seconds). Never stores or logs the token, and never refreshes it."""
    import urllib.error
    import urllib.request
    try:
        creds = _read_oauth()
    except Exception:
        creds = None
    if creds is None:
        return [], "Not signed in to Claude Code with a Claude account", 0
    token, expires = creds
    if expires and expires < time.time():
        return [], "Login expired — open Claude Code once to refresh it", 0
    req = urllib.request.Request(USAGE_URL, headers={
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
        "Accept": "application/json",
        "User-Agent": "turmo-screen",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return [], "Login not accepted — open Claude Code once to refresh it", 0
        if e.code == 429:
            try:
                wait = int(e.headers.get("Retry-After") or 0)
            except ValueError:
                wait = 0
            if wait > 0:
                wait = max(60, wait)
                return [], f"Busy, retrying in {fmt_wait(wait)}", wait
            return [], "Busy (rate limited), retrying soon", 0
        return [], f"Usage service error {e.code}", 0
    except Exception as e:
        return [], f"Offline ({type(e).__name__})", 0
    if not isinstance(data, dict):
        return [], "No limit data returned", 0
    limits = []
    for key, val in data.items():
        if not isinstance(val, dict) or val.get("utilization") is None:
            continue
        resets = parse_ts(val["resets_at"]) if val.get("resets_at") else None
        try:
            percent = float(val["utilization"])
        except (TypeError, ValueError):
            continue
        limits.append(Limit(key, LIMIT_LABELS.get(key, key.replace("_", " ").capitalize()), percent, resets or 0.0))
    order = list(LIMIT_LABELS)
    limits.sort(key=lambda l: order.index(l.key) if l.key in order else len(order))
    return limits, ("OK" if limits else "No limit data returned"), 0


class LimitsWatcher:
    """Refreshes plan limits in the background every 2 minutes.
    After a failure it retries sooner (30 s, then 1, 2, 4 min...) and keeps showing the last good numbers."""

    def __init__(self, interval=120, fetch=None):
        self.interval = interval
        self.fetch = fetch or fetch_limits
        self._fails = 0
        self.limits = []
        self.status = "Not checked yet"
        self.updated = 0.0
        self.enabled = True
        self._thread = None
        self._wake = threading.Event()

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="limits", daemon=True)
            self._thread.start()

    def refresh_now(self):
        self._wake.set()

    def get(self, key):
        for l in self.limits:
            if l.key == key:
                return l
        return None

    def _run(self):
        while True:
            wait = self.interval
            if self.enabled:
                limits, status, retry_after = self.fetch()
                if limits:
                    self.limits = limits
                    self.updated = time.time()
                    self._fails = 0
                else:
                    if self.limits and time.time() - self.updated > 30 * 60:
                        self.limits = []  # too old to trust
                    self._fails += 1
                    wait = max(retry_after, min(self.interval * 4, 30 * 2 ** min(self._fails - 1, 10)))
                self.status = status
            else:
                self.status = "Turned off"
            self._wake.wait(wait)
            self._wake.clear()


class UsageWatcher:
    """Background thread keeping fresh Stats (polls every second)."""

    def __init__(self, interval=1.0):
        self.interval = interval
        self.store = UsageStore()
        self.stats = Stats()
        self._computed = 0.0
        self._thread = None
        self._stop = threading.Event()

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="usage", daemon=True)
            self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                now = time.time()
                # Rates fade as time passes, so recompute now and then even if nothing is written.
                if self.store.poll() or now - self._computed >= 5 or now < self._computed:
                    self._computed = now
                    self.stats = compute(self.store.entries, now)
            except Exception:
                pass
            self._stop.wait(self.interval)

    def take_finished(self):
        out, self.store.finished = self.store.finished, []
        return out

    def stop(self):
        self._stop.set()
