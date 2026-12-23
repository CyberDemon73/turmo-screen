from tests.home import HOME  # noqa: I001
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

from PySide6.QtCore import Qt

from tests.test_app import Running, until
from turmoscreen import cli, inbox, integrations
from turmoscreen.modes import devices

CLI = [sys.executable, "-I", str(Path(cli.__file__))]


def folder(name):
    box = inbox.Inbox(Path(HOME) / name)
    box.open()
    return box


def turmo(box, *args, **more):
    return subprocess.run([*CLI, "--inbox", box.folder, *args], capture_output=True, text=True, timeout=20, **more)


class Command(unittest.TestCase):
    def test_messages(self):
        box = folder("msg")
        for args, want in ((["scan finished", "--text", "12 hosts", "--color", "green"],
                            {"kind": "message", "title": "scan finished", "text": "12 hosts", "color": [96, 208, 128]}),
                           (["--task", "call mom"], {"kind": "task", "text": "call mom"}),
                           (["--mode", "clock"], {"kind": "mode", "mode": "clock"}),
                           (["--progress", "60%", "dumping", "--id", "a"], {"kind": "progress", "key": "a", "title": "dumping",
                                                                            "text": "", "percent": 60.0, "failed": False, "pid": None})):
            r = turmo(box, *args)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            self.assertEqual(box.read(), [want])
        self.assertEqual(turmo(box, "--progress", "140").returncode, 2)
        self.assertEqual(os.listdir(box.folder), ["app.pid"])

    def test_run_passes_everything_through(self):
        box = folder("run")
        r = turmo(box, "--run", sys.executable, "-c", "import sys; print(sys.stdin.read()); sys.exit(3)", "--color", "SECRET", input="in")
        self.assertEqual((r.returncode, r.stdout), (3, "in\n"))
        m = box.read()[0]
        self.assertEqual((m["kind"], m["code"]), ("ended", 3))
        self.assertNotIn("SECRET", json.dumps(m))
        self.assertEqual(turmo(box, "--run", "no-such-program").returncode, 127)

    @unittest.skipIf(sys.platform == "win32", "POSIX signals")
    def test_signals_reach_the_command(self):
        box = folder("int")
        for number, stop in ((signal.SIGINT, os.killpg), (signal.SIGTERM, os.kill)):  # Ctrl+C goes to the whole group
            p = subprocess.Popen([*CLI, "--inbox", box.folder, "--run", "sleep", "30"], start_new_session=True,
                                 preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))  # background jobs ignore it
            time.sleep(1)
            stop(p.pid, number)
            self.assertEqual(p.wait(10), 128 + number)
            self.assertEqual(box.read()[0]["code"], -number)

    def test_app_not_running(self):
        box = folder("off")
        box.close()
        r = turmo(box, "hello")
        self.assertEqual((r.returncode, os.listdir(box.folder)), (1, []))
        self.assertIn("not running", r.stderr)
        self.assertEqual(turmo(box, "--run", sys.executable, "-c", "print(1)").stdout, "1\n", "commands run anyway")
        self.assertEqual(turmo(box, "--hook", "claude", input="{}").returncode, 0)

    def test_hook_is_silent_and_discreet(self):
        box = folder("hook")
        event = {"session_id": "s", "cwd": "/home/x/shop", "hook_event_name": "PermissionRequest", "tool_name": "Bash",
                 "tool_input": {"command": "SECRET"}, "transcript_path": "/x/t.jsonl"}
        for text in (json.dumps(event), "not json", "[]", "", json.dumps({**event, "hook_event_name": "Stop"}),
                     json.dumps({**event, "hook_event_name": "PreToolUse"})):
            r = turmo(box, "--hook", "claude", input=text)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), text)
        found = box.read()
        self.assertEqual([(m["kind"], m["tool"], m["project"]) for m in found], [("wait", "Bash", "shop")])
        self.assertNotIn("SECRET", json.dumps(found))


class Folder(unittest.TestCase):
    def test_odd_files(self):
        box = folder("odd")
        d = Path(box.folder)
        (d / "1-1.json").write_text("{broken")
        (d / "2-1.json").write_text('{"kind": "message", "title": "ok"}')
        (d / "3-1.json").write_text('"text"')
        (d / "4-1.json").write_text('{"kind": "x", "pad": "' + "a" * 20000 + '"}')
        (d / "5-1.json").write_text("[" * 9000)
        (d / "6-1.json").write_text('{"kind": "message", "title": "old"}')
        os.utime(d / "6-1.json", (1, 1))
        (d / "7-1.tmp").write_text("half")
        (d / "notes.json").write_text("somebody else's")
        if os.name == "posix":
            os.symlink(d / "notes.json", d / "8-1.json")
        self.assertEqual(box.read(), [{"kind": "message", "title": "ok"}])
        self.assertEqual(sorted(os.listdir(d)), ["7-1.tmp", "app.pid", "notes.json"])
        self.assertEqual((d / "notes.json").read_text(), "somebody else's")
        self.assertEqual(inbox.words("a\x1b[1m\n b\u202e" + "c" * 99, 8), "a [1m b ")


class Waiting(unittest.TestCase):
    def wait(self, w, now, **more):
        return w.message({"kind": "wait", "agent": "claude", "key": "k", "session": "s", "at": now, "tool": "Bash", **more}, now)

    def test_come_and_go(self):
        w, now = inbox.Waits(), time.time()
        self.assertTrue(self.wait(w, now))
        self.assertFalse(self.wait(w, now), "the same question twice")
        self.assertFalse(self.wait(w, now, key="n", late=True), "a reminder of it")
        self.assertFalse(self.wait(w, now, key="z", agent="other"))
        self.assertFalse(w.message({"kind": "wait", "agent": "claude", "key": "o", "at": now - 300}, now))
        self.assertEqual(w.current.reason, "wants to run a command")
        w.check(now + 1)
        self.assertEqual(len(w.items), 1)
        w.message({"kind": "answered", "agent": "claude", "key": "k"})
        self.assertIsNone(w.current)
        self.wait(w, now, pid=2 ** 22 + 5)
        w.check(now)
        self.assertIsNone(w.current, "the agent is gone")
        self.wait(w, now)
        w.check(now + 3 * 3600)
        self.assertIsNone(w.current)

    def test_transcript_tells_when_it_is_over(self):
        path, now = Path(HOME) / "t.jsonl", time.time()

        def add(kind, content, **more):
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now + 5)) + ".000Z"
            with open(path, "a") as f:
                f.write(json.dumps({"type": kind, "timestamp": stamp, "message": {"content": content}, **more}) + "\n")
        ask = {"command": "ls"}
        add("assistant", [{"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "other"}}])
        add("assistant", [{"type": "tool_use", "id": "b", "name": "Bash", "input": ask}])
        w = inbox.Waits()
        self.wait(w, now, transcript=str(path), input=cli.digest(ask))
        w.check(now)
        add("user", [{"type": "tool_result", "tool_use_id": "a"}])
        add("user", "a note from the program", isMeta=True)
        w.check(now)
        self.assertEqual(len(w.items), 1, "another tool's result is not the answer")
        add("user", [{"type": "tool_result", "tool_use_id": "b"}])
        w.check(now)
        self.assertEqual(len(w.items), 0)
        self.wait(w, now, transcript=str(path), input="unknown")
        w.check(now)
        self.assertEqual(len(w.items), 0, "a question that cannot be found ends with the next answer")

    @unittest.skipIf(sys.platform == "win32", "starts a POSIX shell")
    def test_an_allowed_command_ends_it(self):
        def start(*command):
            p = subprocess.Popen(command)
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
        start("sleep", "20")  # already running when it asks
        w = inbox.Waits()
        self.wait(w, time.time(), pid=os.getpid())
        start("sh", "-c", "sleep 20; : turmo")  # another question's hook
        self.assertFalse(until(lambda: w.check() or not w.items, 3))
        start("sleep", "20")
        self.assertTrue(until(lambda: w.check() or not w.items, 6))

    def test_bars(self):
        b, now = inbox.Bars(), time.time()
        m = {"kind": "progress", "key": "a", "title": "dump", "percent": 10}
        self.assertIsNone(b.message(m, now))
        self.assertIsNone(b.message({**m, "title": "", "percent": 50}, now + 1))
        self.assertEqual((b.current["title"], b.current["percent"]), ("dump", 50))
        self.assertEqual(b.message({"key": "a", "percent": None, "failed": True}, now), ("dump", "", True))
        self.assertIsNone(b.current)
        b.message({**m, "pid": 2 ** 22 + 5, "percent": float("nan")}, now)
        b.check(now)
        self.assertIsNone(b.current, "its script is gone")


class Links(unittest.TestCase):
    def test_claude_settings_are_kept(self):
        hook = integrations.ClaudeHook()
        self.assertTrue(str(hook.path).startswith(HOME))
        self.assertFalse(hook.available())
        hook.path.parent.mkdir(parents=True)
        mine = {"model": "x", "ünï": [1], "hooks": {"PermissionRequest": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}],
                                                    "Stop": [{"hooks": [{"type": "command", "command": "bye"}]}]}, "z": {"a": 1}}
        text = json.dumps(mine, indent=2, ensure_ascii=False) + "\n"
        hook.path.write_text(text, encoding="utf-8")
        os.chmod(hook.path, 0o600)
        self.assertIn("three hooks", hook.plan())
        for _ in range(2):  # setting it up again must not add it twice
            hook.install()
            self.assertTrue(hook.installed())
        now = json.loads(hook.path.read_text(encoding="utf-8"))
        self.assertEqual([len(now["hooks"][e]) for e in ("PermissionRequest", "PreToolUse", "Notification", "Stop")], [2, 1, 1, 1])
        self.assertEqual(now["hooks"]["PermissionRequest"][0], mine["hooks"]["PermissionRequest"][0])
        self.assertTrue(all(h["async"] for h in now["hooks"]["PreToolUse"][0]["hooks"]))
        if os.name == "posix":
            self.assertEqual(hook.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual((hook.path.parent / "settings.before-turmo.json").read_text(encoding="utf-8"), text)
        # the stored command really works, started without a shell, as Claude Code does with "args"
        box = inbox.Inbox()
        box.open()
        event = json.dumps({"session_id": "s", "cwd": "/a/b", "hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion", "tool_input": {}})
        ours = now["hooks"]["PreToolUse"][0]["hooks"][0]
        r = subprocess.run([ours["command"], *ours["args"]], input=event, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual([m["tool"] for m in box.read()], ["AskUserQuestion"])
        hook.remove()
        self.assertEqual(hook.path.read_text(encoding="utf-8"), text, "back to exactly what it was")
        self.assertFalse(hook.script.exists())
        hook.path.write_text("{}\n")
        hook.install()
        hook.remove()
        self.assertEqual(json.loads(hook.path.read_text()), {})
        for broken in ("{not json", "[]", '{"hooks": []}', '{"hooks": {"Stop": 5}}'):
            hook.path.write_text(broken)
            with self.assertRaises(integrations.Refused):
                hook.install()
            self.assertEqual(hook.path.read_text(), broken)

    def test_files_of_others_are_left_alone(self):
        for link in (integrations.OpenCodePlugin(), integrations.Command()):
            self.assertTrue(str(link.path).startswith(HOME))
            link.path.parent.mkdir(parents=True, exist_ok=True)
            link.path.write_text("not ours")
            with self.assertRaises(integrations.Refused):
                link.install()
            link.remove()
            self.assertEqual(link.path.read_text(), "not ours")
            link.path.unlink()
            link.install()
            self.assertTrue(link.installed())
            link.path.write_text(link.path.read_text() + "\n// from-last-year")
            link.refresh()
            self.assertNotIn("from-last-year", link.path.read_text())
            link.remove()
            self.assertFalse(link.path.exists())


class OnTheScreen(Running):
    def test_all_of_it(self):
        self.start("outside", mode="message")
        e, box = self.engine, inbox.Inbox()
        wanted = []
        e.modeWanted.connect(wanted.append, Qt.ConnectionType.DirectConnection)

        def send(**m):
            cli.send(box.folder, m)
        self.assertTrue(cli.app_running(box.folder))
        send(kind="message", title="Hello", text="x", color=[1, 2, 3])
        self.assertTrue(until(lambda: e._banner and e._banner[:3] == ("Hello", "x", (1, 2, 3))))
        send(kind="progress", key="a", title="dump", percent=40)
        self.assertTrue(until(lambda: e.bars.current))
        send(kind="wait", agent="claude", key="k", tool="Bash", project="shop", at=time.time())
        self.assertTrue(until(lambda: e._wait_picture is not None))
        self.assertEqual(e._period(), 1 / 60)
        e.set_mode("clock")  # choosing a mode makes the big picture give way
        self.assertTrue(until(lambda: e.mode.id == "clock" and e._takeover == 0))
        self.assertEqual(len(e.waits.items), 1)
        send(kind="answered", agent="claude", key="k")
        send(kind="progress", key="a", percent=100)
        send(kind="ended", title="make", code=2, seconds=70)
        send(kind="mode", mode="tasks")
        send(kind="mode", mode="nothing")
        send(kind="task", text="call mom tomorrow")
        send(kind="unknown")
        self.assertTrue(until(lambda: self.modes["tasks"].book.tasks and not e.waits.items and not e.bars.items))
        self.assertEqual((wanted, self.modes["jobs"].tracker.finished[0][0::3]), (["tasks"], ("make", 2)))
        self.assertIn(("make failed", "Exit code 2 after 1m", (248, 88, 72)), list(e._waiting))
        e.show_waiting_demo()
        self.assertTrue(until(lambda: e.waits.items))
        e.dismiss()
        self.assertTrue(until(lambda: not e.waits.items))
        e.stop()
        self.assertFalse(cli.app_running(box.folder))


class Icon(unittest.TestCase):
    def test_every_size_is_drawn_for_itself(self):
        from PIL import Image, ImageChops

        import build
        from turmoscreen.draw import app_icon_image
        real = sys.platform
        self.addCleanup(setattr, sys, "platform", real)
        for name, kind in (("win32", ".ico"), ("darwin", ".icns"), ("linux", ".png")):
            sys.platform = name
            path = build.save_icon(Path(HOME))
            sys.platform = real
            self.assertEqual(path.suffix, kind)
            Image.open(path).load()
        for size in (16, 32, 48, 256):
            icon = Image.open(Path(HOME) / "icon.ico")
            icon.size = (size, size)
            self.assertIsNone(ImageChops.difference(icon.convert("RGBA"), app_icon_image(size)).getbbox())


class Devices(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "Linux only, and its folder names are not allowed there")
    def test_usb(self):
        root = Path(HOME) / "usb"

        def make(name, vendor, product, serial, *faces, number="5", title="Pixel"):
            (root / name).mkdir(parents=True)
            for k, v in (("idVendor", vendor), ("idProduct", product), ("serial", serial), ("devnum", number), ("product", title)):
                (root / name / k).write_text(v + "\n")
            for i, face in enumerate(faces):
                f = root / name / f"{name}:1.{i}"
                f.mkdir()
                for k, v in zip(("Class", "SubClass", "Protocol"), face.split()):
                    (f / f"bInterface{k}").write_text(v + "\n")
        make("1-1", "05ac", "12a8", "0000803000112233445566AB", title="iPhone")
        make("1-2", "05ac", "1281", "CPID:8030 ECID:00AB12 IBFL:3C")
        make("1-3", "18d1", "4ee7", "ABC123", "06 01 01", "ff 42 01")
        make("1-4", "18d1", "4ee0", "XYZ", "ff 42 03")
        make("1-5", "1a86", "5722", "USB35INCHIPSV2")
        got = devices.usb_phones(str(root))
        self.assertEqual({k: v[:2] for k, v in got.items()}, {
            "00008030-00112233445566AB": ("ios", "ok"), "00AB12": ("ios", "recovery"), "ABC123": ("android", "usb"),
            "XYZ": ("android", "fastboot")})

    def test_adb(self):
        """Against a stand-in for the adb server."""
        server = socket.create_server(("127.0.0.1", 0))
        os.environ["ANDROID_ADB_SERVER_PORT"] = str(server.getsockname()[1])
        self.addCleanup(os.environ.pop, "ANDROID_ADB_SERVER_PORT")
        asked = []

        def serve():
            while True:
                try:
                    c, _ = server.accept()
                except OSError:
                    return
                with c, c.makefile("rb") as f:
                    while True:
                        n = f.read(4)
                        if len(n) < 4:
                            break
                        q = f.read(int(n, 16)).decode()
                        asked.append(q)
                        c.sendall(b"OKAY")
                        if q == "host:devices-l":
                            body = b"S1 device usb:1 product:a model:Pixel_9 device:b\nS2 unauthorized usb:2\n"
                            c.sendall(b"%04x" % len(body) + body)
                            break
                        if q.startswith("shell:"):
                            c.sendall(b"\nPixel 9\n16\nCurrent Battery Service state:\n  level: 81\n  status: 2\n")
                            break
        threading.Thread(target=serve, daemon=True).start()
        self.addCleanup(server.close)
        found = devices.adb_phones()
        self.assertEqual({k: v[:3] for k, v in found.items()}, {"S1": ("android", "ok", "Pixel 9"), "S2": ("android", "unauthorized", "Android phone")})
        d = devices.Device("S1", "android", "ok", "x", 0)
        d.look()
        self.assertEqual((d.name, d.system, d.battery, d.charging), ("Pixel 9", "Android 16", 81, True))
        self.assertNotIn("host:start-server", asked)

    def test_dropping_off(self):
        now = {"a": ("ios", "ok", "Phone", "5")}
        w = devices.Watcher(lambda: dict(now))
        looks = []
        devices.Device.look, real = lambda d: looks.append(d.key), devices.Device.look
        self.addCleanup(setattr, devices.Device, "look", real)
        w.scan(now=100)
        self.assertEqual((len(w.devices), len(w.events), looks), (1, 0, ["a"]))
        now["a"] = ("ios", "ok", "Phone", "6")
        w.scan(now=102)
        self.assertEqual((w.devices[0].drops, len(w.events)), (1, 2))
        now.clear()
        w.scan(now=104)
        self.assertEqual((w.devices, w.take_news()), ((), []))
        w.scan(now=113)
        self.assertEqual([(d.key, at) for d, at in w.take_news()], [("a", 104)])
        w.scan(now=130)
        self.assertEqual(w.take_news(), [], "only once")
        now["a"] = ("ios", "recovery", "Phone", "7")
        w.scan(now=140)
        self.assertEqual((w.devices[0].state, w.devices[0].drops), ("recovery", 2))
        self.assertEqual(devices.model_name("iPhone15,2"), "iPhone 14 Pro")
        self.assertEqual(devices.model_name("iPad14,1"), "iPad14,1")


# the engine tests themselves run in test_app
for _name in [n for n in dir(Running) if n.startswith("test_")]:
    setattr(OnTheScreen, _name, None)
del Running
