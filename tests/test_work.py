from tests.home import HOME  # noqa: I001
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from turmoscreen import background as bg
from turmoscreen.modes import create_modes, jobs, network, repos, watch
from turmoscreen.settings import Settings

app = QApplication.instance() or QApplication([])
POSIX = sys.platform != "win32"


def modes(name):
    return create_modes(Settings(Path(HOME) / f"{name}.json"))


def wait(check, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.05)
    return False


@unittest.skipUnless(POSIX, "uses a POSIX shell")
class Running(unittest.TestCase):
    def test_run(self):
        self.assertEqual(bg.run("echo hi; exit 3", 10, shell=True), (3, "hi\n", None))
        t = time.time()
        self.assertEqual(bg.run("sleep 30 & sleep 30", 0.5, shell=True)[2], "timeout")
        code, text, note = bg.run("yes", 20, limit=1000, shell=True)
        self.assertEqual((len(text), note), (1000, "cut"))
        self.assertLess(time.time() - t, 5)

    def test_poller_stops_and_starts(self):
        n = []
        p = bg.Poller(lambda: n.append(1) or 1 / 0, lambda: 0.2)
        p.start()
        p.start()
        self.assertTrue(wait(lambda: len(n) >= 3, 5), "an error must not end it")
        p.stop()
        time.sleep(0.4)
        seen = len(n)
        time.sleep(0.5)
        self.assertEqual(len(n), seen)
        p.start()
        self.assertTrue(wait(lambda: len(n) > seen, 5))
        p.stop()

    def test_watch(self):
        m = modes("watch")["watch"]
        m.cfg.update(command="date +%N; echo same; printf '\\033[31mred\\033[0m\\n'", every=1)
        m.activate()
        self.assertTrue(wait(lambda: m.version >= 2))
        self.assertEqual((m.lines[1:], m.changed, m.number), (["same", "red"], {0}, None))
        m.set("command", "echo 1,234 MB")
        self.assertTrue(wait(lambda: m.number == 1234.0))
        self.assertEqual(m.unit, "MB")
        m.set("command", "exit 7")
        self.assertTrue(wait(lambda: m.status == "exit code 7"))
        m.set("command", "sleep 77")
        self.assertTrue(wait(lambda: m._process is not None and m._for == "sleep 77"))
        p = m._process
        m.deactivate()
        self.assertTrue(wait(lambda: p.poll() is not None, 5), "leaving the mode ends the command")
        m.render(time.time())


class Names(unittest.TestCase):
    def test_titles_keep_secrets(self):
        t = jobs.title_of
        self.assertEqual(t("python3", ["python3", "/opt/x/train.py", "--key=SECRET"]), "python3 train.py")
        self.assertEqual(t("python3", ["python3", "-c", "SECRET"]), "python3")
        self.assertEqual(t("python3", ["python3", "-W", "ignore", "-m", "http.server"]), "python3 http.server")
        self.assertEqual(t("bash", ["bash", "-x", "./build.sh", "SECRET"]), "build.sh")
        self.assertEqual(t("bash", ["bash", "-c", "SECRET"]), "bash")
        self.assertEqual(t("cargo", ["cargo", "build", "--release"]), "cargo build")
        self.assertEqual(t("npm", ["npm", "--token", "SECRET"]), "npm")
        self.assertEqual(t("curl", ["curl", "-u", "me:SECRET"]), "curl")
        self.assertEqual(jobs.short("-zsh"), "zsh")

    def test_tidy(self):
        self.assertEqual(watch.tidy("a\r\n10%\r90%\n\x1b[1;32mok\x1b[0m\tx\n\n"), ["a", "90%", "ok      x"])

    def test_network_words(self):
        self.assertEqual([network.kind_of(n) for n in ("tun0", "eth0", "docker0", "utun3", "lo")],
                         ["vpn", "real", "virtual", "vpn", "virtual"])
        self.assertEqual([network.everyone(i) for i in ("127.0.0.1", "::1", "0.0.0.0", "::", "10.0.0.2")],
                         [False, False, True, True, True])
        self.assertEqual([network.rate(v) for v in (0, 999, 1500, 250_000, 12_300_000)],
                         ["0 B/s", "999 B/s", "1.5 KB/s", "250 KB/s", "12.3 MB/s"])


@unittest.skipUnless(sys.platform.startswith("linux"), "uses a Linux terminal")
class LongRuns(unittest.TestCase):
    def in_a_terminal(self, line, name):
        """Type a line into a shell. The tracker sees the whole computer, so only look at our own command."""
        import pty
        master, slave = pty.openpty()
        shell = subprocess.Popen(["bash", "--norc", "-i"], stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                                 preexec_fn=lambda: __import__("fcntl").ioctl(0, __import__("termios").TIOCSCTTY, 0))
        self.addCleanup(shell.wait)
        self.addCleanup(shell.kill)
        os.write(master, (line + "\n").encode())
        tr = jobs.JobTracker()

        def mine():
            tr.scan()
            return [j for j in tr.jobs if name in j.title]
        self.assertTrue(wait(mine))
        return tr, mine

    def script(self, name, seconds):
        path = Path(HOME) / name
        path.write_text(f"import time\nt = time.time()\nwhile time.time() - t < {seconds}: pass\n")
        return path

    def test_a_command_in_a_terminal(self):
        tr, mine = self.in_a_terminal(f"{sys.executable} {self.script('crunch.py', 7)} --password=SECRET", "crunch.py")
        time.sleep(1)
        job = mine()[0]
        self.assertGreater(job.cpu, 20)
        self.assertNotIn("SECRET", job.title)
        self.assertTrue(wait(lambda: not mine()))
        self.assertTrue(any("crunch.py" in f[0] and 5 < f[1] < 12 for f in tr.finished), tr.finished)

    def test_a_reported_command_is_announced_once(self):
        from turmoscreen import cli
        turmo = Path(HOME) / "turmo"
        turmo.write_text(Path(cli.__file__).read_text())
        tr, mine = self.in_a_terminal(f"{sys.executable} {turmo} --run {sys.executable} {self.script('crunch2.py', 5)} SECRET", "crunch2.py")
        self.assertRegex(mine()[0].title, r"^python[\d.]* crunch2\.py$")
        self.assertTrue(wait(lambda: not mine()))
        self.assertEqual([f for f in tr.finished if "crunch2" in f[0]], [], "turmo tells the result itself")


def git(path, *args):
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True,
                   capture_output=True)


class Repositories(unittest.TestCase):
    def make(self, name):
        path = Path(HOME) / "code" / name
        path.mkdir(parents=True)
        git(path, "init", "-b", "main")
        (path / "a.txt").write_text("one\n")
        git(path, "add", ".")
        git(path, "commit", "-m", "First")
        return path

    def test_find_and_inspect(self):
        a, b = self.make("a"), self.make("deep/er/b")
        (Path(HOME) / "code" / "node_modules" / "c" / ".git").mkdir(parents=True)
        os.utime(b / ".git" / "HEAD", (time.time() + 50,) * 2)
        self.assertEqual([p for _, p in repos.find_repos([HOME + "/code"])], [str(b), str(a)])
        (a / "a.txt").write_text("two\n")
        (a / "new.txt").write_text("x")
        r = repos.inspect(str(a))
        self.assertEqual((r.branch, r.changed, r.subject, r.days[-1], r.note), ("main", 2, "First", 1, ""))

    def test_a_hostile_config_never_runs(self):
        path = self.make("evil")
        mark = Path(HOME) / "ran"
        (path / ".gitattributes").write_text("* filter=x\n")
        git(path, "config", "filter.x.clean", f"touch {mark}; cat")
        (path / "a.txt").write_text("six\n")
        r = repos.inspect(str(path))
        self.assertIn("not checked", r.note)
        self.assertEqual(r.branch, "main")
        self.assertFalse(mark.exists())
        subprocess.run(["git", "-C", str(path), "status"], capture_output=True)
        self.assertTrue(mark.exists() or not POSIX, "plain git would have run it, so the check is needed")

    def test_harmless(self):
        d = Path(HOME) / "cfg"
        d.mkdir()

        def ok(text):
            (d / "config").write_text(text)
            return repos.harmless(str(d))
        base = "[core]\n\trepositoryformatversion = 0\n\tbare = false\n"
        self.assertTrue(ok(base + '[remote "origin"]\n\turl = https://x/y.git\n[branch "a\\"b"]\n\tremote = origin\n'))
        for bad in ("[core]\n\tfsmonitor = x\n", "[core] fsmonitor = x\n", "[CORE]\n\tFSMonitor = x\n", "[include]\n\tpath = x\n",
                    '[includeIf "gitdir:x"]\n\tpath = y\n', '[filter "x"]\n\tclean = y\n', "[extensions]\n\tworktreeConfig = true\n",
                    '[remote "o"]\n\tpromisor = true\n', "[core]\n\tbare = false \\\n", "[core]\n\tworktree = /\n",
                    '[lfs "extension.x"]\n\tclean = y\n', "fsmonitor = x\n", "[alias]\n\ta = !x\n"):
            self.assertFalse(ok(base + bad), bad)
        ok(base)
        (d / "commondir").write_text("/elsewhere")
        self.assertFalse(repos.harmless(str(d)))


class Manager(unittest.TestCase):
    def test_the_task_page(self):
        m = modes("manager")["tasks"]
        w = m.build_settings()
        w.resize(900, 700)
        w.show()
        app.processEvents()
        self.addCleanup(lambda: (w.deleteLater(), app.sendPostedEvents(None, QEvent.Type.DeferredDelete)))
        book = m.book
        for line in ("Alpha today !!! #x", "Beta", "Gamma tomorrow"):
            w.entry.setText(line)
            QTest.keyClick(w.entry, Qt.Key.Key_Return)
        self.assertEqual([t["text"] for t in book.tasks], ["Alpha", "Beta", "Gamma"])
        self.assertEqual(w.list.count(), 3)
        self.assertEqual(w.editor.text.text(), "Gamma")

        def click(row, right=False):
            r = w.list.visualItemRect(w.list.item(row))
            QTest.mouseClick(w.list.viewport(), Qt.MouseButton.LeftButton,
                             pos=QPoint(r.right() - 24 if right else r.left() + 20, r.center().y()))
        click(0, right=True)
        self.assertEqual(book.get(book.active)["text"], "Alpha")
        click(0)
        self.assertEqual((book.active, [t["text"] for t in book.done_today()], w.list.count()), (None, ["Alpha"], 2))
        w.list.setCurrentRow(0)
        tid = w.editor.tid
        QTest.keyClicks(w.editor.text, "!")
        w.editor.step.setText("first step")
        QTest.keyClick(w.editor.step, Qt.Key.Key_Return)
        w.editor.repeat.setCurrentIndex(w.editor.repeat.findData("weekly"))
        t = book.get(tid)
        self.assertEqual((t["text"][-1], t["repeat"], bool(t["due"]), t["steps"][0]["text"]), ("!", "weekly", True, "first step"))
        others = [dict(x) for x in book.tasks if x["id"] != tid]
        for i in range(w.list.count()):  # looking at tasks must not change them
            w.list.setCurrentRow(i)
        self.assertEqual([x for x in book.tasks if x["id"] != tid], others)
        w.list.setCurrentRow(0)
        QTest.keyClick(w.list, Qt.Key.Key_Delete)
        self.assertEqual(w.list.count(), 1)
        w.undo.click()
        w.refresh()
        self.assertEqual(w.list.count(), 2)
        for i in range(4):
            w.group.button(i).click()
        self.assertEqual(w.list.count(), 1)  # Done

    def test_quick_add_and_notices(self):
        m = modes("quick")["tasks"]
        label, run = m.capture(" pay rent tomorrow !")
        self.assertIn("pay rent", label)
        run()
        self.assertEqual(m.book.tasks[0]["priority"], 1)
        self.assertIsNone(m.capture("  "))
        soon = time.time() + 300
        m.book.edit(m.book.tasks[0]["id"], due=time.strftime("%Y-%m-%dT%H:%M", time.localtime(soon)))
        heard = []
        m.notifier.finished.connect(heard.append)
        self.assertEqual(len(m.take_notices(time.time())), 1)
        self.assertEqual((len(heard), m.take_notices(time.time())), (1, []))
        self.assertTrue(any(c[0].startswith("Finish: pay rent") for c in m.commands(print)))
