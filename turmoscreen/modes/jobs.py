"""Long Runs: the commands running in your terminals (builds, scans, trainings), and a notice when a long one ends.

Only program and script names are read out, never whole command lines, because those can hold passwords.
"""
import math
import os
import time
from collections import deque

from PIL import Image, ImageDraw

from ..background import Poller
from ..cli import SHELLS, script_of, short, title_of
from ..draw import BG, CLAWD_COLOR, MINT, MUTED, PANEL, TEXT, blend, draw_mono, ellipsize, fmt_clock, fmt_span
from ..fonts import font
from ..inbox import number, words
from .base import Mode, panel

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

AGENTS = {"claude": CLAWD_COLOR, "opencode": MINT}
IGNORED = set("""claude opencode vi vim nvim nano emacs less more man most ssh mosh top htop btop atop glances watch
    tmux screen su code codium obsidian firefox firefox-esr chrome chromium brave thunderbird turmoscreen gdm-x-session
    startx xinit dbus-launch dbus-run-session ssh-agent gpg-agent""".split())
WRAPPERS = {"sudo", "doas", "env", "nohup", "time", "nice", "ionice", "stdbuf", "setsid", "proxychains4", "torsocks"}
AMBER, GREEN, RED = (248, 180, 72), (96, 208, 128), (248, 88, 72)
YOUNG = 3.0          # seconds a command must live before it is worth showing
KEEP = 6             # finished runs remembered


def lasted(seconds):
    return f"{seconds:.0f} s" if seconds < 60 else fmt_span(seconds)


class Proc:
    __slots__ = ("handle", "pid", "ppid", "name", "created", "terminal", "args")

    def __init__(self, pid):
        self.handle = psutil.Process(pid)
        self.pid, self.args = pid, None
        with self.handle.oneshot():
            self.ppid, self.created = self.handle.ppid(), self.handle.create_time()
            self.name = short(self.handle.name())
            self.terminal = "?"  # not known on Windows
            if hasattr(self.handle, "terminal"):
                try:
                    self.terminal = self.handle.terminal()
                except psutil.Error:
                    self.terminal = None

    def cmdline(self):
        if self.args is None:
            try:
                self.args = self.handle.cmdline()
            except (psutil.Error, OSError):
                self.args = []
        return self.args


class Job:
    def __init__(self, key, started, agent):
        self.key, self.started, self.agent = key, started, agent
        self.title, self.count, self.cpu, self.total, self.mem, self.paused = "", 0, 0.0, 0.0, 0, False
        self.hist = deque([0.0] * 60, maxlen=60)
        self.busy_at = 0.0
        self.reported = False  # started with `turmo --run`, which tells the result itself


class JobTracker:
    def __init__(self, ignored=lambda: ()):
        self._ignored = ignored
        self._procs, self._jobs = {}, {}
        self._at = self._round = 0
        self.jobs = ()            # (Job, ...) as of the last scan; replaced, never changed
        self.finished = ()        # (title, seconds, ended at, exit code or None), newest first
        self.version = 0
        self._news = []

    # --- which processes are there
    def _refresh(self, now):
        pids = set(psutil.pids())
        self._round += 1
        for pid in [p for p in self._procs if p not in pids]:
            del self._procs[pid]
        fresh = 0
        for pid in pids:
            p = self._procs.get(pid)
            try:
                if p is None or (pid + self._round) % 40 == 0 and p.handle.create_time() != psutil.Process(pid).create_time():
                    self._procs[pid] = Proc(pid)
                    fresh += 1
                    if fresh % 12 == 0:
                        time.sleep(0.002)  # let the picture be drawn: the first round reads hundreds
                elif now - p.created < 20:  # a shell forks first and becomes the program a moment later
                    name = short(psutil.Process(pid).name())
                    if name != p.name:
                        p.name, p.args = name, None
            except (psutil.Error, OSError):
                self._procs.pop(pid, None)

    def _roots(self, now):
        """The processes that were started from a shell and are not shells themselves (scripts count as programs)."""
        procs, skip = self._procs, IGNORED | {s.lower() for s in self._ignored()}
        found = {}
        for p in procs.values():
            parent = procs.get(p.ppid)
            low = p.name.lower()
            if parent is None or parent.name.lower() not in SHELLS or low in skip or p.pid == os.getpid():
                continue
            if low in SHELLS and script_of(p.cmdline()) is None:
                continue
            found[p.pid] = p
        out = []
        for p in found.values():
            agent, up, inner = None, procs.get(p.ppid), False
            for _ in range(40):
                if up is None:
                    break
                if up.pid in found and p.terminal in (None, up.terminal):  # part of that run
                    inner = True  # (in a terminal of its own it is not: say the window was opened from a shell)
                    break
                if agent is None and up.name.lower() in AGENTS:
                    agent = up.name.lower()
                up = procs.get(up.ppid)
            if not inner and (p.terminal or agent) and now - p.created >= YOUNG:
                out.append((p, agent))
        return out

    def scan(self, now=None):
        now = time.time() if now is None else now
        self._refresh(now)
        children = {}
        for p in self._procs.values():
            children.setdefault(p.ppid, []).append(p)
        groups = {}
        for p, agent in self._roots(now):
            try:
                group = os.getpgid(p.pid) if hasattr(os, "getpgid") else p.pid
            except OSError:
                continue
            groups.setdefault((p.ppid, group), []).append((p, agent))
        dt = max(0.1, now - self._at) if self._at else 0
        self._at = now
        for key, members in groups.items():
            members.sort(key=lambda m: (m[0].created, m[0].pid))
            job = self._jobs.get(key)
            if job is None:
                job = self._jobs[key] = Job(key, members[0][0].created, members[0][1])
            self._measure(job, [m[0] for m in members], children, dt, now)
        for key in [k for k in self._jobs if k not in groups]:
            job = self._jobs.pop(key)
            if self._shown(job, now) and not job.reported:
                self.finished = ((job.title, now - job.started, now, None), *self.finished)[:KEEP]
                self._news.append(job)
        jobs = [j for j in self._jobs.values() if self._shown(j, now)]
        self.jobs = tuple(sorted(jobs, key=lambda j: (now - j.busy_at > 60, j.started)))
        self.version += 1

    @staticmethod
    def _shown(job, now):
        """Helpers that agents keep running (servers for their tools) sit idle: those are not runs."""
        return job.agent is None or now - job.busy_at < 60 or job.total > 0.02 * (now - job.started)

    @staticmethod
    def _measure(job, members, children, dt, now):
        total = mem = count = 0
        todo, seen = list(members), set()
        while todo:
            p = todo.pop()
            if p.pid in seen:
                continue
            seen.add(p.pid)
            todo += children.get(p.pid, ())
            try:
                with p.handle.oneshot():
                    c = p.handle.cpu_times()
                    mem += p.handle.memory_info().rss
                # children that already ended are counted in their parent, so the sum only grows
                total += c.user + c.system + getattr(c, "children_user", 0) + getattr(c, "children_system", 0)
                count += 1
            except (psutil.Error, OSError):
                continue
        cpu = max(0.0, total - job.total) / dt * 100 if dt and job.count else 0.0
        job.cpu, job.total, job.mem, job.count = cpu, max(total, job.total), mem, count
        job.hist.append(cpu)
        if cpu >= 3:
            job.busy_at = now
        titles = []
        for p in members[:2]:
            while children.get(p.pid) and (p.name.lower() in WRAPPERS or script_of(p.cmdline()) == "turmo"):
                job.reported |= p.name.lower() not in WRAPPERS
                p = children[p.pid][0]  # sudo make -> make
            titles.append(title_of(p.name, p.cmdline()))
        job.title = " | ".join(titles)
        try:
            job.paused = members[0].handle.status() == psutil.STATUS_STOPPED
        except (psutil.Error, OSError):
            pass

    def report(self, title, seconds, code, now):
        """A run that `turmo --run` reports as ended."""
        self.finished = ((title, seconds, now, code), *self.finished)[:KEEP]
        self.version += 1

    def take_news(self):
        out, self._news = self._news, []
        return out


class JobsMode(Mode):
    id = "jobs"
    name = "Long Runs"
    group = "Work"
    description = ("Commands running in your terminals: how long, how busy, and a notice on the screen when a long one "
                   "ends. Only program and script names are read, never the full command line. Start a command with  "
                   "turmo --run  to see whether it worked, too.")
    DEFAULTS = {"notify": True, "min_seconds": 120, "ignore": ""}

    def __init__(self, settings):
        super().__init__(settings)
        self.tracker = JobTracker(lambda: self.cfg["ignore"].replace(",", " ").split())
        self.showing = False
        self.poller = Poller(self.tracker.scan, lambda: 2.0 if self.showing else 5.0)
        self._key = self._img = None
        self._phase, self._last = {}, 0.0

    def fps(self):
        return 60.0 if any(j.cpu >= 1 for j in self.tracker.jobs) else 4.0

    def activate(self):
        self.showing = True
        if psutil:
            self.poller.start()
            self.poller.poke()

    def deactivate(self):
        self.showing = False
        if not self.cfg["notify"]:
            self.poller.stop()

    def shutdown(self):
        self.poller.stop()

    def take_notices(self, now):
        if self.cfg["notify"] and psutil:
            self.poller.start()
        elif not self.showing:
            self.poller.stop()
        out = []
        for job in self.tracker.take_news():
            seconds = now - job.started
            if self.cfg["notify"] and job.agent is None and seconds >= self.cfg["min_seconds"] and job.total >= 1:
                out.append((f"{job.title} has ended", f"Ran for {lasted(seconds)}", AMBER))
        return out

    def run_ended(self, m, now):
        """A command started with `turmo --run` ended: remember it, and the banner to show."""
        title, seconds = words(m.get("title"), 40) or "The command", max(0.0, number(m.get("seconds")))
        code = m.get("code") if isinstance(m.get("code"), int) else None
        self.tracker.report(title, seconds, code, now)
        if code:
            return f"{title} failed", f"Exit code {code} after {lasted(seconds)}", RED
        return f"{title} worked", f"Took {lasted(seconds)}", GREEN

    # ------------------------------------------------------------ picture
    def _spots(self):
        """Where the spinners go: (x, y, radius) for the big card and each row."""
        n = len(self.tracker.jobs)
        top = 212 if self.portrait else 176
        return [(30, 72, 11)] + [(28, top + 20 + i * 38, 8) for i in range(min(n - 1, 5 if self.portrait else 3))]

    def render(self, now):
        t = self.tracker
        jobs = t.jobs
        key = (t.version, self.size, len(jobs), int(now // 30))
        if key != self._key:
            self._img, self._key = self._draw(jobs, now), key
        img = self._img.copy()
        d = ImageDraw.Draw(img)
        dt, self._last = min(0.1, max(0.0, now - self._last)), now
        for i, (job, (x, y, r)) in enumerate(zip(jobs, self._spots())):
            color = AMBER if job.cpu >= 1 else MUTED
            a = self._phase[job.key] = self._phase.get(job.key, 0.0) + dt * (0 if job.cpu < 1 else 1.5 + min(job.cpu, 800) / 120)
            for k in range(3):
                b = a - k * 0.45
                s = (3 if i == 0 else 2) - k * 0.6
                px, py = x + r * math.cos(b), y + r * math.sin(b)
                d.ellipse((px - s, py - s, px + s, py + s), fill=blend(color, PANEL if i == 0 else BG, k * 0.3))
            clock = "paused" if job.paused else fmt_clock(now - job.started)
            if i == 0:
                f = font(40, "bold")
                draw_mono(d, (20, 128), clock, f, TEXT, anchor="ls") if not job.paused else \
                    d.text((20, 128), clock, font=f, fill=MUTED, anchor="ls")
            else:
                draw_mono(d, (self.size[0] - 12, y + 6), clock, font(16, "semibold"), TEXT, anchor="rs") if not job.paused \
                    else d.text((self.size[0] - 12, y + 6), clock, font=font(16), fill=MUTED, anchor="rs")
        if len(self._phase) > 50:
            self._phase = {j.key: self._phase.get(j.key, 0.0) for j in jobs}
        return img

    def _draw(self, jobs, now):
        w, h = self.size
        img = Image.new("RGB", (w, h), BG)
        d = ImageDraw.Draw(img)
        d.text((14, 32), "Long Runs", font=font(22, "bold"), fill=TEXT, anchor="ls")
        busy = sum(j.cpu for j in jobs)
        note = (f"{len(jobs)} running" + ("" if self.portrait else f" · {busy / 100:.1f} of {psutil.cpu_count()} cores") if jobs else
                "psutil is missing" if psutil is None else "watching")
        d.text((w - 14, 32), note, font=font(14), fill=MUTED, anchor="rs")
        y = 60
        if jobs:
            self._hero(d, jobs[0], (8, 46, w - 8, 200 if self.portrait else 164))
            for job, (x, y, _) in zip(jobs[1:], self._spots()[1:]):
                f = font(16)
                right = w - 12 - max(66, font(16, "semibold").getlength("0" * len(fmt_clock(now - job.started)))) - 12
                cpu = f"{job.cpu:.0f}%"
                d.text((right, y + 6), cpu, font=font(14), fill=AMBER if job.cpu >= 1 else MUTED, anchor="rs")
                self._name(d, job, 46, y + 6, f, right - 46 - 48)
            y = (self._spots()[-1][1] + 34) if len(jobs) > 1 else (232 if self.portrait else 196)
            hidden = len(jobs) - len(self._spots())
            if hidden > 0:
                d.text((46, y), f"and {hidden} more", font=font(13), fill=MUTED, anchor="ls")
                y += 26
        else:
            d.text((w / 2, 116), "Nothing is running", font=font(26, "semibold"), fill=TEXT, anchor="ms")
            d.text((w / 2, 142), "Commands from your terminals appear here", font=font(14), fill=MUTED, anchor="ms")
            y = 196
        done = self.tracker.finished
        if done and y + 20 < h:
            d.text((14, y), "ENDED", font=font(11, "semibold"), fill=MUTED, anchor="ls")
            for title, seconds, at, code in done:
                y += 24
                if y > h - 8:
                    break
                ago = "just now" if now - at < 60 else fmt_span(now - at) + " ago"
                d.text((w - 14, y), f"{lasted(seconds)} · {ago}", font=font(13), fill=MUTED, anchor="rs")
                d.ellipse((16, y - 9, 24, y - 1), fill=MUTED if code is None else RED if code else GREEN)
                d.text((34, y), ellipsize(title, font(15), w - 34 - 160), font=font(15), fill=TEXT, anchor="ls")
        return img

    @staticmethod
    def _name(d, job, x, y, f, width):
        if job.agent:  # started by an AI agent
            d.rounded_rectangle((x, y - 10, x + 9, y - 1), radius=2, fill=AGENTS[job.agent])
            x, width = x + 15, width - 15
        d.text((x, y), ellipsize(job.title, f, width), font=f, fill=TEXT, anchor="ls")

    def _hero(self, d, job, box):
        x0, y0, x1, y1 = box
        d.rounded_rectangle(box, radius=14, fill=PANEL)
        self._name(d, job, 54, y0 + 33, font(21, "semibold"), x1 - 70)
        # the graph fills the right part of the card
        gx0, gx1, gy1 = (20, x1 - 14, y1 - 12) if self.portrait else (250, x1 - 14, y1 - 12)
        gy0 = y1 - (42 if self.portrait else 66)
        top = max(100.0, *job.hist)
        pts = [(gx0 + (gx1 - gx0) * i / 59, gy1 - (gy1 - gy0) * v / top) for i, v in enumerate(job.hist)]
        d.polygon([*pts, (gx1, gy1), (gx0, gy1)], fill=blend(PANEL, AMBER, 0.22))
        d.line(pts, fill=AMBER, width=2)
        mem = f"{job.mem / 2**30:.1f} GB" if job.mem >= 2**30 else f"{job.mem / 2**20:.0f} MB"
        bits = [f"{job.cpu:.0f}% CPU", mem]
        if job.count > 1 and not self.portrait:
            bits.append(f"{job.count} processes")
        if self.portrait:
            d.text((x1 - 14, y0 + 82), bits[0], font=font(14, "semibold"), fill=AMBER, anchor="rs")
            d.text((x1 - 14, y0 + 62), mem, font=font(14), fill=MUTED, anchor="rs")
        else:
            d.text((20, y1 - 13), " · ".join(bits), font=font(13), fill=MUTED, anchor="ls")

    def build_settings(self):
        from PySide6.QtWidgets import QCheckBox, QLineEdit, QSpinBox
        w, form = panel(self)
        notify = QCheckBox("Tell me on the screen when a long run ends")
        notify.setChecked(self.cfg["notify"])
        notify.toggled.connect(lambda v: self.set("notify", v))
        form.addRow("Notice:", notify)
        least = QSpinBox()
        least.setRange(5, 36000)
        least.setSuffix(" s")
        least.setValue(int(self.cfg["min_seconds"]))
        least.valueChanged.connect(lambda v: self.set("min_seconds", v))
        form.addRow("Only if it ran for:", least)
        ignore = QLineEdit(self.cfg["ignore"])
        ignore.setPlaceholderText("program names to leave out, e.g.  qemu ngrok")
        ignore.textChanged.connect(lambda v: self.set("ignore", v))
        form.addRow("Leave out:", ignore)
        return w
