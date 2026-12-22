"""Repos: every git project on this computer at a glance: uncommitted work, unpushed commits and recent days.

Repositories can come from anywhere, and git runs programs that a repository's own config names (filters, monitors).
So git is only run where that config holds nothing but harmless settings; see harmless().
"""
import os
import re
from datetime import date

from PIL import Image, ImageDraw

from ..background import Every, Poller, clean_env, run
from ..draw import BG, MUTED, PANEL, TEXT, blend, ellipsize
from ..fonts import font
from .base import Mode, panel

SKIP = {"node_modules", "venv", "env", "site-packages", "vendor", "target", "build", "dist", "Library", "AppData", "snap"}
DAYS = 14
AMBER, GREEN, BLUE, GRAY = (248, 180, 72), (96, 208, 128), (104, 176, 248), (112, 112, 112)
_CORE = {"repositoryformatversion", "filemode", "bare", "logallrefupdates", "ignorecase", "precomposeunicode", "symlinks",
         "autocrlf", "eol", "safecrlf", "longpaths", "abbrev", "quotepath", "compression"}
# Sections a repository's config may have: the keys that are fine, or None for all of them.
_FINE = {"core": _CORE, "extensions": {"objectformat", "refstorage"}, "lfs": {"repositoryformatversion", "access", "locksverify"},
         "remote": None, "branch": None, "user": None, "submodule": None, "pull": None, "push": None, "fetch": None,
         "color": None, "init": None, "gui": None}
_NEVER = {"promisor", "partialclonefilter"}  # would make git fetch over the network


def harmless(gitdir):
    """Whether git can be run in this repository without its config being able to start other programs."""
    if any(os.path.lexists(os.path.join(gitdir, n)) for n in ("commondir", "config.worktree")):
        return False
    try:
        with open(os.path.join(gitdir, "config"), encoding="latin-1") as f:
            text = f.read(262145)
    except OSError:
        return False
    if len(text) > 262144:
        return False
    section = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in "#;":
            continue
        m = re.fullmatch(r'\[([A-Za-z0-9.-]+)(?:\s+"(?:[^"\\]|\\.)*")?\]', line)
        if m:
            section = m.group(1).lower()
            if section not in _FINE:
                return False
            continue
        key = re.match(r"[A-Za-z][A-Za-z0-9-]*", line)
        if section is None or not key or line.endswith("\\"):
            return False
        key = key.group().lower()
        if key in _NEVER or _FINE[section] is not None and key not in _FINE[section]:
            return False
    return True


def find_repos(roots, depth=4):
    """[(last used, path)] of the git repositories under `roots`, the most recently used first."""
    found = {}
    for root in roots:
        todo = [(os.path.realpath(os.path.expanduser(root)), 0)]
        while todo:
            path, level = todo.pop()
            try:
                with os.scandir(path) as it:
                    entries = [e for e in it if e.is_dir(follow_symlinks=False)]
            except OSError:
                continue
            for e in entries:
                if e.name == ".git":
                    found[path] = used(path)
                elif level < depth and not e.name.startswith(".") and e.name not in SKIP:
                    todo.append((e.path, level + 1))
    return sorted(((t, p) for p, t in found.items()), reverse=True)


def used(path):
    """When a repository was last worked with, by the files git touches."""
    times = [0.0]
    for name in ("HEAD", "index", os.path.join("logs", "HEAD")):
        try:
            times.append(os.stat(os.path.join(path, ".git", name)).st_mtime)
        except OSError:
            pass
    return max(times)


class Repo:
    """What the screen shows of one repository."""

    def __init__(self, path):
        self.path, self.name = path, os.path.basename(path)
        self.branch, self.changed, self.ahead, self.behind, self.upstream = "", 0, 0, 0, False
        self.last, self.subject, self.days, self.note = 0, "", [0] * DAYS, ""

    @property
    def color(self):
        return GRAY if self.note else AMBER if self.changed else BLUE if self.ahead else GREEN


def inspect(path):
    r = Repo(path)
    gitdir = os.path.join(path, ".git")
    try:  # the branch is readable without git
        with open(os.path.join(gitdir, "HEAD"), encoding="utf-8", errors="replace") as f:
            head = f.read(500).strip()
        r.branch = head[16:] if head.startswith("ref: refs/heads/") else head[:8]
    except OSError:
        pass
    if not harmless(gitdir):
        r.note = "not checked: unusual git config"
        return r
    env = clean_env(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", LC_ALL="C",
                    GIT_CEILING_DIRECTORIES=os.path.dirname(path))
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"):
        env.pop(k, None)
    git = ["git", "--no-pager", "-C", path, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull,
           "-c", "log.showSignature=false"]
    try:
        code, out, note = run([*git, "status", "--porcelain=v2", "--branch", "--ignore-submodules=all"], 15, 1 << 20,
                              errors=False, env=env)
        if note == "timeout" or code and note is None:
            r.note = "too slow to check" if note else "git could not read it"
            return r
        for line in out.splitlines():
            if line.startswith("# branch.head "):
                r.branch = r.branch if line.endswith("(detached)") else line[14:]
            elif line.startswith("# branch.ab "):
                a, b = line[12:].split()
                r.ahead, r.behind, r.upstream = int(a), -int(b), True
            elif line and line[0] in "12u?":
                r.changed += 1
        code, out, _ = run([*git, "log", "-300", "--format=%ct%x09%s"], 15, 1 << 18, errors=False, env=env)
    except OSError:
        r.note = "git is not installed"
        return r
    today = date.today()
    for i, line in enumerate(out.splitlines()):
        ts, _, subject = line.partition("\t")
        if not ts.isdigit():
            continue
        if i == 0:
            r.last, r.subject = int(ts), subject
        ago = (today - date.fromtimestamp(int(ts))).days
        if 0 <= ago < DAYS:
            r.days[DAYS - 1 - ago] += 1
    return r


def ago(ts, now):
    s = max(0, now - ts)
    if s < 3600:
        return f"{int(s // 60)} min"
    return f"{int(s // 3600)} h" if s < 86400 else f"{int(s // 86400)} d" if s < 86400 * 60 else f"{int(s // (86400 * 30))} mo"


class ReposMode(Mode):
    id = "repos"
    name = "Repos"
    group = "Work"
    description = ("Your git projects at a glance: uncommitted changes, unpushed commits, and commits of the last two "
                   "weeks. It only reads; nothing is fetched or changed.")
    DEFAULTS = {"folders": "~", "subjects": True, "only_open": False}

    def __init__(self, settings):
        super().__init__(settings)
        self.repos, self.total, self.version, self.loaded = (), 0, 0, False
        self._found, self._search = [], Every(300)
        self.poller = Poller(self._scan, lambda: 30.0)
        self._key = self._img = None

    def fps(self):
        return 2.0

    def activate(self):
        self.poller.start()

    def deactivate(self):
        self.poller.stop()

    shutdown = deactivate

    def _scan(self):
        if self._search.due() or not self._found:
            self._found = [p for _, p in find_repos([f.strip() for f in self.cfg["folders"].split(",") if f.strip()] or ["~"])]
        order = sorted(self._found, key=used, reverse=True)[:16]
        repos = []
        for path in order:
            if not self.poller.running:
                return
            repos.append(inspect(path))
            if not self.loaded:  # the first round fills in as it goes
                self.repos, self.total, self.version = tuple(repos), len(self._found), self.version + 1
        names = [r.name for r in repos]
        for r in repos:  # two copies of a project: tell them apart by their folder
            if names.count(r.name) > 1:
                r.name = os.path.join(os.path.basename(os.path.dirname(r.path)), r.name)
        self.repos, self.total, self.loaded = tuple(repos), len(self._found), True
        self.version += 1

    def render(self, now):
        key = (self.version, self.size, int(now // 60), self.cfg["subjects"], self.cfg["only_open"])
        if key != self._key:
            self._img, self._key = self._draw(now), key
        return self._img

    def _draw(self, now):
        w, h = self.size
        img = Image.new("RGB", (w, h), BG)
        d = ImageDraw.Draw(img)
        repos = self.repos
        today = sum(r.days[-1] for r in repos)
        d.text((14, 32), "Repos", font=font(22, "bold"), fill=TEXT, anchor="ls")
        dirty, ahead = sum(1 for r in repos if r.changed), sum(1 for r in repos if r.ahead)
        x = w - 14
        for text, color in ((f"{today} commit{'s' if today != 1 else ''} today", MUTED), (f"{ahead} to push", BLUE),
                            (f"{dirty} changed", AMBER))[2 if self.portrait else 0:]:
            f = font(14)
            if repos:
                d.text((x, 32), text, font=f, fill=color, anchor="rs")
                x -= f.getlength(text) + 16
        shown = [r for r in repos if r.changed or r.ahead] if self.cfg["only_open"] else repos
        if not shown:
            msg = ("All committed and pushed" if repos else "No git projects found" if self.loaded else "Looking for git projects…")
            d.text((w / 2, h / 2 + 8), msg, font=font(20, "semibold"), fill=MUTED, anchor="ms")
            return img
        row = 53
        rows = (h - 46) // row
        for i, r in enumerate(shown[:rows]):
            y = 46 + i * row
            d.rounded_rectangle((8, y, w - 8, y + row - 6), radius=10, fill=PANEL)
            d.rounded_rectangle((8, y + 8, 12, y + row - 14), radius=2, fill=r.color)
            bars = w - 18 - DAYS * 5
            if not self.portrait or not r.note:
                top = max(3, max(r.days))
                for k, n in enumerate(r.days):
                    bh = 2 if not n else 5 + 19 * n / top
                    d.rectangle((bars + k * 5, y + 34 - bh, bars + k * 5 + 2, y + 34), fill=r.color if n else (72, 72, 72))
            f, right = font(17, "semibold"), bars - 12
            status = [(f"±{r.changed}" if self.portrait else f"{r.changed} changed", AMBER)] if r.changed else []
            if r.ahead or r.behind:
                status.append((" ".join(x for x in (f"↑{r.ahead}" if r.ahead else "", f"↓{r.behind}" if r.behind else "") if x), BLUE))
            if not status and not r.note:
                status = [("clean", GREEN)]
            sx = right
            for text, color in status[::-1]:
                d.text((sx, y + 21), text, font=font(13, "semibold"), fill=color, anchor="rs")
                sx -= font(13, "semibold").getlength(text) + 10
            d.text((20, y + 21), ellipsize(r.name, f, sx - 26), font=f, fill=TEXT, anchor="ls")
            line = r.note or " · ".join(x for x in (r.branch, ago(r.last, now) if r.last else "no commits yet",
                                                    r.subject if self.cfg["subjects"] else "") if x)
            d.text((20, y + 39), ellipsize(line, font(13), right - 20), font=font(13), fill=blend(MUTED, PANEL, 0.1), anchor="ls")
        return img

    def build_settings(self):
        from PySide6.QtWidgets import QCheckBox, QLineEdit
        w, form = panel(self)
        folders = QLineEdit(self.cfg["folders"])
        folders.setPlaceholderText("~/projects, ~/work")

        def changed():
            if folders.text() != self.cfg["folders"]:
                self.set("folders", folders.text())
                self._found, self.loaded = [], False
                self.poller.poke()
        folders.editingFinished.connect(changed)
        form.addRow("Look in:", folders)
        for key, label in (("only_open", "Only projects with uncommitted or unpushed work"),
                           ("subjects", "Show the last commit message")):
            box = QCheckBox(label)
            box.setChecked(self.cfg[key])
            box.toggled.connect(lambda v, k=key: self.set(k, v))
            form.addRow("", box)
        return w
