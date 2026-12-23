"""Connections to other programs, each switched on by the user: hooks in Claude Code and opencode that say when the
agent waits, and the `turmo` command. Every one can be taken out again, and touches nothing but its own entries."""
import functools
import json
import os
import pkgutil
import shutil
import sys
from pathlib import Path

from .inbox import Inbox
from .background import run
from .settings import config_dir

MARK = "Turmo Screen command line"
PLUGIN_MARK = "// Turmo Screen: tells the app when opencode waits for you"
PLUGIN = PLUGIN_MARK + """ (written by the app; remove it there or delete this file)
import fs from "node:fs"
import path from "node:path"

const inbox = __INBOX__
let count = 0

function send(message) {
  try {
    if (!fs.existsSync(path.join(inbox, "app.pid"))) return // the app is not running
    const name = path.join(inbox, `${Date.now()}${String(count++ % 1000000).padStart(6, "0")}-${process.pid}`)
    fs.writeFileSync(name + ".tmp", JSON.stringify(message), { mode: 0o600, flag: "wx" })
    fs.renameSync(name + ".tmp", name + ".json")
  } catch {} // never get in opencode's way
}

export default {
  id: "turmo-screen",
  setup(ctx) {
    const stop = new AbortController()
    const project = path.basename(ctx.location?.directory ?? "")
    const wait = (key, session, why, tool) =>
      send({ kind: "wait", agent: "opencode", key, session, why, tool, project, pid: process.pid, at: Date.now() / 1000 })
    const answered = (key) => send({ kind: "answered", agent: "opencode", key })
    ;(async () => {
      try {
        const types = ["permission.asked", "permission.replied", "form.created", "form.replied", "form.cancelled"]
        for await (const { type, data } of ctx.event.subscribe({ types, signal: stop.signal })) {
          if (type === "permission.asked") wait(data.id, data.sessionID, "permission", data.action)
          else if (type === "form.created") wait(data.form.id, data.form.sessionID, "question", "")
          else answered(data.requestID ?? data.id)
        }
      } catch {}
    })()
    return () => stop.abort()
  },
}
"""


def write(path, text, mode=None):
    """Replace a file in one step, keeping its permissions and any link that leads to it."""
    path = Path(os.path.realpath(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode is None:
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    tmp = path.with_name(f".{path.name}.turmo-{os.getpid()}")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def script_text():
    """The command's own source, which also ships inside the built app."""
    return pkgutil.get_data("turmoscreen", "cli.py").decode("utf-8")


def read(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


@functools.lru_cache(maxsize=1)
def python():
    """A Python for the scripts: the packaged app cannot run them itself."""
    if not getattr(sys, "frozen", False):
        return sys.executable
    for name in ("python3", "python") if sys.platform != "win32" else ("py", "python"):
        found = shutil.which(name)
        if found and (sys.platform != "win32" or works(found)):
            return found
    return None


def works(program):
    """Windows has a "python" that only offers to install it from the Store."""
    try:
        return run([program, "-I", "-c", "pass"], 10)[0] == 0
    except OSError:
        return False


class Refused(Exception):
    """Something is in the way; the text says what."""


# ---------------------------------------------------------------- Claude Code
class ClaudeHook:
    id = "claude"
    name = "Claude Code"
    EVENTS = (("PermissionRequest", ""), ("PreToolUse", "AskUserQuestion|ExitPlanMode"),
              ("Notification", "permission_prompt|elicitation_dialog|elicitation_url_dialog"))

    def __init__(self):
        self.path = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"
        self.script = config_dir() / "turmo.py"

    def available(self):
        return self.path.parent.is_dir()

    def entry(self):
        # With "args" no shell is involved. On Windows it could be Git Bash or PowerShell, which quote differently, and
        # there a hook that fails in PowerShell can block Claude.
        return {"type": "command", "command": python() or "python3", "args": ["-I", str(self.script), "--hook", "claude"],
                "async": True, "timeout": 10}

    def _mine(self, handler):
        if not isinstance(handler, dict):
            return False
        args = handler.get("args") if isinstance(handler.get("args"), list) else []
        words = " ".join(map(str, (handler.get("command"), *args)))
        return str(self.script) in words and "--hook" in words

    def _load(self):
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise Refused(f"{self.path} could not be read, so it was left alone: {e}") from None
        hooks = data.get("hooks", {}) if isinstance(data, dict) else None
        if not isinstance(hooks, dict) or not all(isinstance(v, list) for v in hooks.values()):
            raise Refused(f"{self.path} has an unexpected layout, so it was left alone")
        return data

    def installed(self):
        try:
            hooks = self._load().get("hooks", {})
        except Refused:
            return False
        return all(any(self._mine(h) for g in hooks.get(event, []) if isinstance(g, dict) for h in g.get("hooks") or [])
                   for event, _ in self.EVENTS)

    def plan(self):
        """What installing changes, for the user to read first."""
        entry = self.entry()
        lines = [f'  "{event}"' + (f"  (only {matcher.replace('|', ', ')})" if matcher else "") for event, matcher in self.EVENTS]
        return (f"This adds three hooks to\n{self.path}\n\n" + "\n".join(lines) + f"\n\nEach one runs:\n{' '.join((entry['command'], *entry['args']))}\n\n"
                "in the background when Claude asks you something. It passes on which kind of tool is asking and the folder's "
                "name, never the command or the text. It cannot allow, block or change anything. A copy of the file as it is "
                "now is kept next to it.")

    def _without(self, data):
        hooks = {}
        for event, groups in data.get("hooks", {}).items():
            kept = []
            for g in groups:
                if isinstance(g, dict) and any(self._mine(h) for h in g.get("hooks") or []):
                    rest = [h for h in g["hooks"] if not self._mine(h)]
                    if rest:
                        kept.append({**g, "hooks": rest})
                else:
                    kept.append(g)
            if kept or not groups:
                hooks[event] = kept
        # every other setting stays where it is; "hooks" goes only if nothing but ours was in it
        return {k: hooks if k == "hooks" else v for k, v in data.items() if k != "hooks" or hooks or not data["hooks"]}

    def _store(self, data):
        if self.path.exists():
            backup = self.path.with_name("settings.before-turmo.json")
            if not backup.exists():
                shutil.copy2(self.path, backup)
        write(self.path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    def install(self):
        if python() is None:
            raise Refused("Python 3 is needed for this and was not found")
        data = self._without(self._load())
        hooks = dict(data.get("hooks", {}))
        for event, matcher in self.EVENTS:
            group = {"matcher": matcher} if matcher else {}
            hooks[event] = [*hooks.get(event, []), {**group, "hooks": [self.entry()]}]
        write(self.script, script_text())
        self._store({**data, "hooks": hooks})

    def remove(self):
        data = self._load()
        clean = self._without(data)
        if clean != data:
            self._store(clean)
        self.script.unlink(missing_ok=True)

    def refresh(self):
        if self.script.exists() and read(self.script) != script_text():
            write(self.script, script_text())


# ---------------------------------------------------------------- opencode
class OpenCodePlugin:
    id = "opencode"
    name = "opencode"

    def __init__(self):
        self.folder = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
        self.path = self.folder / "plugins" / "turmo-screen.js"

    def available(self):
        return self.folder.is_dir()

    def installed(self):
        return read(self.path).startswith(PLUGIN_MARK)

    def text(self):
        return PLUGIN.replace("__INBOX__", json.dumps(Inbox().folder))

    def plan(self):
        return (f"This adds one plugin file:\n{self.path}\n\nIt listens for questions and permission requests and tells this app "
                "that one is open or answered. It passes on the kind of permission and the folder's name, never the command or "
                "the text, and it cannot answer for you. opencode 2 loads it by itself, at the latest when it starts again.")

    def install(self):
        if self.path.exists() and not self.installed():
            raise Refused(f"{self.path} exists and is not from this app, so it was left alone")
        write(self.path, self.text())

    def remove(self):
        if self.installed():
            self.path.unlink()

    def refresh(self):
        if self.installed() and read(self.path) != self.text():
            write(self.path, self.text())


# ---------------------------------------------------------------- the turmo command
class Command:
    id = "turmo"
    name = "turmo command"

    def __init__(self):
        if sys.platform == "win32":
            self.path = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Microsoft" / "WindowsApps" / "turmo.cmd"
        else:
            self.path = Path.home() / ".local" / "bin" / "turmo"
        self.script = config_dir() / "turmo-command.py"  # Windows starts it through the .cmd file

    def available(self):
        return python() is not None

    def installed(self):
        return MARK in read(self.path)[:400]

    def text(self):
        if sys.platform == "win32":
            return f'@rem {MARK}\r\n@"{python()}" "{self.script}" %*\r\n'
        return script_text()

    def plan(self):
        note = ""
        if str(self.path.parent) not in os.environ.get("PATH", "").split(os.pathsep):
            note = f"\n\n{self.path.parent} is not in your PATH yet, so your shell will not find it until you add it."
        return (f"This adds the command\n{self.path}\n\nThen any terminal or script can use the screen:\n"
                '  turmo "scan finished"\n  turmo --progress 60 "dumping"\n  turmo --run make -j8\n  turmo --help' + note)

    def install(self):
        if os.path.lexists(self.path) and not self.installed():
            raise Refused(f"{self.path} exists and is not from this app, so it was left alone")
        if sys.platform == "win32":
            write(self.script, script_text())
        write(self.path, self.text(), 0o755)

    def remove(self):
        if self.installed():
            self.path.unlink()
            self.script.unlink(missing_ok=True)

    def refresh(self):
        if self.installed() and read(self.path) != self.text().replace("\r\n", "\n"):
            self.install()


def all_links():
    return [ClaudeHook(), OpenCodePlugin(), Command()]


def refresh():
    """After an update of the app: bring what is installed up to date. Only a built app does this."""
    if getattr(sys, "frozen", False):
        for link in all_links():
            link.refresh()
