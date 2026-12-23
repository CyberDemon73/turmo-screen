"""What other programs tell the app: messages, progress, and AI agents that wait for an answer.

They arrive as small files in a private folder (see cli.py). Everything in them is shown as text or looked up in a
fixed list; nothing is ever run or opened because a message says so.
"""
import json
import os
import re
import stat
import time
from datetime import datetime

from .cli import digest
from .settings import config_dir

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

NAME = re.compile(r"\d+-\w+\.(json|tmp)")
MAX_SIZE, MAX_AGE, MAX_AT_ONCE = 16384, 120, 50
WAIT_LIMIT = 2 * 3600       # a wait nobody ended is forgotten after this
PROGRESS_LIMIT = 30 * 60    # and a bar nobody moved after this
AGENTS = {"claude": "Claude", "opencode": "opencode"}
READ_BACK = 1 << 19         # how much of a transcript's end is searched for the question itself


def words(value, limit=80):
    """Text from outside, made fit to be drawn."""
    text = value if isinstance(value, str) else ""
    return " ".join("".join(c if c.isprintable() else " " for c in text[:limit * 4]).split())[:limit]


def number(value, default=0.0):
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and abs(value) < 1e15
    return value if ok else default


class Inbox:
    def __init__(self, folder=None):
        self.folder = str(folder or config_dir() / "inbox")

    def open(self):
        """Say that the app is here."""
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        if os.name == "posix":
            os.chmod(self.folder, 0o700)
        with open(os.path.join(self.folder, "app.pid"), "w") as f:
            f.write(str(os.getpid()))

    def close(self):
        path = os.path.join(self.folder, "app.pid")
        try:
            with open(path) as f:
                mine = f.read(20) == str(os.getpid())
            if mine:
                os.remove(path)
        except OSError:
            pass

    def read(self, now=None):
        """The messages that came in, oldest first. Each is removed; unfinished, old and odd ones are dropped."""
        now = time.time() if now is None else now
        try:
            with os.scandir(self.folder) as it:
                names = sorted(e.name for e in it if NAME.fullmatch(e.name))
        except OSError:
            return []
        out = []
        for name in names[:MAX_AT_ONCE]:
            path = os.path.join(self.folder, name)
            try:
                s = os.lstat(path)
                old = now - s.st_mtime > MAX_AGE
                if name.endswith(".tmp"):
                    if old:
                        os.remove(path)
                    continue
                message = None
                if stat.S_ISREG(s.st_mode) and s.st_size <= MAX_SIZE and not old:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        message = json.load(f)
            except (OSError, ValueError, RecursionError):
                message = None
            try:
                os.remove(path)
            except OSError:
                pass
            if isinstance(message, dict) and isinstance(message.get("kind"), str):
                out.append(message)
        return out


# ---------------------------------------------------------------- agents that wait for an answer
def children(pid):
    try:
        return psutil.Process(pid).children() if pid and psutil is not None else []
    except (psutil.Error, OSError):
        return []


class Wait:
    def __init__(self, m, now):
        self.agent = m["agent"]
        self.key = m["key"][:300]
        self.session = words(m.get("session"), 100)
        self.tool = words(m.get("tool"), 80)
        self.project = words(m.get("project"), 60)
        self.why = m.get("why") if m.get("why") in ("question", "permission") else ""
        self.at = min(now, number(m.get("at"), now))
        self.pid = m.get("pid") if isinstance(m.get("pid"), int) and m.get("pid") > 1 else None
        self.input = m.get("input") if isinstance(m.get("input"), str) else None
        path = m.get("transcript")
        self.transcript = path if isinstance(path, str) and path.endswith(".jsonl") and os.path.isabs(path) else None
        self.offset = None
        self.tool_id = None
        self.before = {c.pid for c in children(self.pid)}  # what the agent was already running when it asked
        self.seen = {}                                     # {pid: when it was first seen} of what it started since

    @property
    def reason(self):
        """What it waits for, in a few words."""
        t = self.tool.lower()
        if self.why == "question" or t in ("askuserquestion", "question"):
            return "has a question for you"
        if t == "exitplanmode":
            return "has a plan to approve"
        if t in ("bash", "shell", "powershell"):
            return "wants to run a command"
        if t in ("edit", "write", "multiedit", "notebookedit", "patch", "apply_patch"):
            return "wants to change a file"
        if t in ("webfetch", "websearch"):
            return "wants to go online"
        if t.startswith("mcp__"):
            return "wants to use " + t.split("__")[1].replace("_", " ")[:24]
        return f"wants to use {self.tool[:24]}" if t else "is waiting for your answer"


class Waits:
    """Agents that wait for the user, from the moment they ask until the answer shows."""

    def __init__(self):
        self.items = {}

    @property
    def current(self):
        """The one waiting longest, or None."""
        return min(self.items.values(), key=lambda w: w.at, default=None)

    def message(self, m, now=None):
        """Take in a "wait" or "answered" message. True if somebody new is waiting."""
        now = time.time() if now is None else now
        key = m.get("key")
        if not isinstance(key, str) or not key or m.get("agent") not in AGENTS:
            return False
        if m["kind"] == "answered":
            self.items.pop(key[:300], None)
            return False
        w = Wait(m, now)
        if w.key in self.items or now - w.at > 60:
            return False
        if m.get("late") and any(o.session == w.session for o in self.items.values()):
            return False  # the reminder for a question that is already on the screen
        self.items[w.key] = w
        return True

    def check(self, now=None):
        """Forget the waits that are over."""
        now = time.time() if now is None else now
        for key, w in list(self.items.items()):
            if now - w.at > WAIT_LIMIT or self._gone(w) or self._answered(w) or self._running(w):
                del self.items[key]

    @staticmethod
    def _gone(w):
        return w.pid is not None and psutil is not None and not psutil.pid_exists(w.pid)

    @staticmethod
    def _running(w):
        """An allowed command shows as a new child of the agent long before its result is written down. Start times are
        not used: the system reports them up to a second off, and more after its clock was set."""
        if w.tool.lower() not in ("bash", "shell", "powershell"):
            return False
        now, new = time.monotonic(), [c for c in children(w.pid) if c.pid not in w.before]
        w.seen = {c.pid: w.seen.get(c.pid, now) for c in new}
        for c in new:
            try:
                if now - w.seen[c.pid] > 2 and not any("turmo" in a for a in c.cmdline()):
                    return True
            except (psutil.Error, OSError):
                pass
        return False

    @staticmethod
    def _answered(w):
        """Whether the agent's own transcript shows an answer since: the tool's result, or a new prompt."""
        if w.transcript is None:
            return False
        try:
            size = os.path.getsize(w.transcript)
            if w.offset is None:
                w.offset = max(0, size - READ_BACK)
            if size <= w.offset:
                return False
            with open(w.transcript, "rb") as f:
                f.seek(w.offset)
                data = f.read(1 << 23)
        except OSError:
            return False
        end = data.rfind(b"\n") + 1  # the last line may still be being written
        w.offset += end
        for line in data[:end].splitlines():
            if b'"tool_use"' not in line and b'"user"' not in line:
                continue
            try:
                entry = json.loads(line)
                content = entry["message"]["content"]
            except (ValueError, KeyError, TypeError, RecursionError):
                continue
            blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            if entry.get("type") == "assistant":
                for b in blocks:
                    if b.get("type") == "tool_use" and b.get("name") == w.tool and w.input and digest(b.get("input")) == w.input:
                        w.tool_id = b.get("id")
            elif entry.get("type") == "user" and not entry.get("isMeta"):
                results = [b.get("tool_use_id") for b in blocks if b.get("type") == "tool_result"]
                if w.tool_id is not None and results:
                    if w.tool_id in results:
                        return True
                elif stamp(entry.get("timestamp")) > w.at:
                    return True
        return False


def stamp(text):
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError, TypeError):
        return 0.0


# ---------------------------------------------------------------- progress bars
class Bars:
    def __init__(self):
        self.items = {}   # key -> {"title", "percent", "color", "at", "pid"}

    @property
    def current(self):
        """The bar that moved last, or None."""
        return max(self.items.values(), key=lambda b: b["at"], default=None)

    def message(self, m, now=None):
        """Take in a "progress" message. Returns the bar when it has just ended, as (title, text, failed)."""
        now = time.time() if now is None else now
        key = m.get("key")
        if not isinstance(key, str) or not key:
            return None
        old = self.items.get(key[:100], {})
        title = words(m.get("title")) or old.get("title", "") or "Working"
        value = max(0.0, min(100.0, number(m.get("percent"), old.get("percent", 0.0))))
        if m.get("failed") is True or value >= 100:
            self.items.pop(key[:100], None)
            return title, words(m.get("text"), 120), m.get("failed") is True
        if len(self.items) < 20 or old:
            pid = m.get("pid")
            self.items[key[:100]] = {"title": title, "percent": value, "color": rgb(m), "at": now,
                                     "pid": pid if isinstance(pid, int) and pid > 1 else None}
        return None

    def check(self, now=None):
        """Forget bars whose script is gone, or that nobody moved for long."""
        now = time.time() if now is None else now
        for key, b in list(self.items.items()):
            if now - b["at"] > PROGRESS_LIMIT or b["pid"] and psutil is not None and not psutil.pid_exists(b["pid"]):
                del self.items[key]


def rgb(m, default=(217, 119, 87)):
    c = m.get("color")
    ok = isinstance(c, (list, tuple)) and len(c) == 3 and all(isinstance(v, int) and 0 <= v <= 255 for v in c)
    return tuple(c) if ok else default
