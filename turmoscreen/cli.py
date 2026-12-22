#!/usr/bin/env python3
# Turmo Screen command line (installed by the app; replaced when the app is updated)
"""turmo: send something to the Turmo Screen app from a terminal or a script.

  turmo "scan finished" --text "12 hosts"     a banner on the screen
  turmo --progress 60 "dumping"               a progress bar; 100 ends it, --fail ends it in red
  turmo --run make -j8                        run a command and show whether it worked
  turmo --task "call mom tomorrow 5pm"        add a task
  turmo --mode repos                          switch the screen to a mode

Messages are small files in a private folder that the app looks into, so nothing here can hang or fail your script.
This file uses nothing but the standard library, because it is also copied out of the app and run on its own.
"""
import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time

COLORS = {"orange": (217, 119, 87), "green": (96, 208, 128), "red": (248, 88, 72), "amber": (248, 180, 72),
          "blue": (104, 176, 248)}
SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh", "csh", "tcsh", "ash", "nu", "powershell", "pwsh", "cmd"}
INTERPRETERS = re.compile(r"(python|pypy|node|bun|deno|ruby|perl|php|java|lua|rscript)[\d.]*w?$")
SUBCOMMANDS = set("""cargo npm pnpm yarn npx go git docker podman make just gradle mvn dotnet terraform kubectl helm pip
    uv poetry apt apt-get brew flutter rustup bazel ninja ffuf gobuster hashcat frida objection adb""".split())


# ---------------------------------------------------------------- names that give nothing away
def short(name):
    """A process name without a login shell's dash or .exe."""
    name = re.split(r"[\\/]", name or "")[-1].lstrip("-")
    return name[:-4] if name.lower().endswith(".exe") else name


def script_of(args):
    """The script a shell or interpreter runs, by its file name: "build.sh" of `bash -x build.sh`, else None."""
    it = iter(args[1:])
    for a in it:
        if a in ("-c", "-e", "-p", "--eval", "-", "-s", "-lc", "-ic"):
            return None
        if a == "-m":
            return next(it, None)
        if a in ("-W", "-X", "-r", "--require", "-cp", "-classpath"):
            next(it, None)
        elif not a.startswith("-"):
            return re.split(r"[\\/]", a)[-1] or None
    return None


def title_of(name, args):
    """What to call a command, without giving away its arguments: those can hold passwords."""
    low = name.lower()
    if low in SHELLS or INTERPRETERS.match(low):
        s = script_of(args)
        return ("%s %s" % (name, s) if low not in SHELLS else s)[:40] if s else name
    if low in SUBCOMMANDS and len(args) > 1 and re.fullmatch(r"[a-z][a-z:-]{1,18}", args[1]):
        return "%s %s" % (name, args[1])
    return name


def digest(value):
    """A short fingerprint of a tool's input, to recognise it later without passing its contents on."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:20]


# ---------------------------------------------------------------- the message folder
def inbox_dir():
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        base = os.path.join(os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming"), "Turmo Screen")
    elif sys.platform == "darwin":
        base = os.path.join(home, "Library", "Application Support", "Turmo Screen")
    else:
        base = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "turmoscreen")
    return os.path.join(base, "inbox")


def app_running(folder):
    try:
        with open(os.path.join(folder, "app.pid")) as f:
            pid = int(f.read(20))
    except (OSError, ValueError):
        return False
    if sys.platform == "win32":
        return True  # looking costs more than it is worth; the file goes away when the app closes
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def send(folder, message):
    """Write one message. It gets its final name when it is complete, so the app never reads half of one."""
    name = os.path.join(folder, "%d-%d" % (time.time_ns(), os.getpid()))
    with open(os.open(name + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(message, f)
    os.replace(name + ".tmp", name + ".json")


# ---------------------------------------------------------------- hooks of Claude Code
def agent_pid():
    """The process that started this hook, past the shell in between (Linux; None elsewhere)."""
    pid = os.getppid()
    try:
        for _ in range(5):
            with open("/proc/%d/stat" % pid) as f:
                name, rest = re.match(r"\d+ \((.*)\) (.*)", f.read(), re.S).groups()
            if name not in SHELLS and not name.startswith("python") and name != "env":
                return pid
            pid = int(rest.split()[1])
    except (OSError, ValueError, AttributeError):
        pass
    return None


def claude_wait(event):
    """The message for a Claude Code hook event, or None. Only the kind of tool is passed on, never its contents."""
    kind, session = event.get("hook_event_name"), str(event.get("session_id", ""))[:80]
    out = {"kind": "wait", "agent": "claude", "session": session, "at": time.time(), "pid": agent_pid(),
           "project": os.path.basename(str(event.get("cwd", "")).rstrip("/\\"))[:60],
           "transcript": str(event.get("transcript_path", ""))[:1000]}
    if kind in ("PermissionRequest", "PreToolUse"):
        tool = str(event.get("tool_name", ""))[:80]
        if kind == "PreToolUse" and tool not in ("AskUserQuestion", "ExitPlanMode"):
            return None
        mark = digest(event.get("tool_input"))
        out.update(tool=tool, input=mark, key="%s:%s:%s" % (session, tool, mark))
    elif kind == "Notification":
        if event.get("notification_type") not in ("permission_prompt", "elicitation_dialog", "elicitation_url_dialog"):
            return None
        out.update(tool="", key=session + ":note", late=True)
    else:
        return None
    return out


def hook(folder):
    """Called by Claude Code. Whatever happens, it stays silent and succeeds: it must never get in the way."""
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        if isinstance(event, dict) and app_running(folder):
            message = claude_wait(event)
            if message:
                send(folder, message)
    except Exception:
        pass
    return 0


# ---------------------------------------------------------------- the command
def run(folder, argv, title):
    """Run a command as if it was started directly, then tell the screen how it went."""
    start = time.time()
    try:
        p = subprocess.Popen(argv)
    except OSError as e:
        print("turmo: %s: %s" % (argv[0], e.strerror or e), file=sys.stderr)
        return 127
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C reaches the command by itself
    for name in ("SIGTERM", "SIGHUP"):            # these are sent to one process only: pass them on
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda number, _: p.send_signal(number))
    code = p.wait()
    if app_running(folder):
        try:
            send(folder, {"kind": "ended", "title": title or title_of(short(argv[0]), argv), "code": code,
                          "seconds": time.time() - start})
        except OSError as e:
            print("turmo: could not reach the app: %s" % e, file=sys.stderr)
    return code if code >= 0 else 128 - code


def percent(text):
    try:
        v = float(text.rstrip("%"))
    except ValueError:
        v = -1
    if not 0 <= v <= 100:
        raise argparse.ArgumentTypeError("a number from 0 to 100")
    return v


def main(argv=None):
    p = argparse.ArgumentParser(prog="turmo", formatter_class=argparse.RawDescriptionHelpFormatter,
                                description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n")[1])
    p.add_argument("title", nargs="?", help="what to show")
    p.add_argument("--text", default="", help="a second line under it")
    p.add_argument("--color", choices=sorted(COLORS), help="colour of the banner or bar")
    p.add_argument("--progress", type=percent, metavar="0-100", help="show a progress bar at this point")
    p.add_argument("--fail", action="store_true", help="end the progress bar in red")
    p.add_argument("--id", help="which bar this is, if a script shows more than one")
    p.add_argument("--task", metavar="TEXT", help='add a task, e.g. "call mom tomorrow 5pm"')
    p.add_argument("--mode", metavar="ID", help="switch the screen to a mode, e.g. clock, tasks, repos")
    p.add_argument("--run", nargs=argparse.REMAINDER, metavar="COMMAND", help="run a command and report how it ended")
    p.add_argument("--hook", choices=("claude",), help=argparse.SUPPRESS)
    p.add_argument("--inbox", default=None, help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    folder = a.inbox or inbox_dir()
    if a.hook:
        return hook(folder)
    if a.run is not None:
        if not a.run:
            p.error("--run needs a command")
        return run(folder, a.run, a.title)
    if a.task:
        message = {"kind": "task", "text": a.task}
    elif a.mode:
        message = {"kind": "mode", "mode": a.mode}
    elif a.progress is not None or a.fail:
        message = {"kind": "progress", "key": a.id or "p%d" % os.getppid(), "title": a.title or "", "text": a.text,
                   "percent": a.progress, "failed": a.fail, "pid": None if a.id else os.getppid()}
    elif a.title:
        message = {"kind": "message", "title": a.title, "text": a.text}
    else:
        p.print_help()
        return 2
    if a.color:
        message["color"] = COLORS[a.color]
    if not app_running(folder):
        print("turmo: Turmo Screen is not running", file=sys.stderr)
        return 1
    try:
        send(folder, message)
    except OSError as e:
        print("turmo: could not reach the app: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
