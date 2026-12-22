from tests.home import HOME  # noqa: I001
import json
import time
import unittest
from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication

from tests.fake_panel import FakePanel
from turmoscreen import engine as eng
from turmoscreen import theme
from turmoscreen.modes import GROUPS, MODE_CLASSES, create_modes
from turmoscreen.settings import Settings

app = QApplication.instance() or QApplication([])
theme.apply(app)


def until(check, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if check():
            return True
        time.sleep(0.02)
    return False


def setup(name, **data):
    st = Settings(Path(HOME) / f"{name}.json")
    st.data.update(data)
    modes = create_modes(st)
    modes["opencode"].watcher.use_prices = False
    return st, modes


class Modes(unittest.TestCase):
    def test_every_mode_draws_in_both_orientations(self):
        _, modes = setup("draw")
        for m in modes.values():
            self.assertIn(m.group, GROUPS)
            for size in ((480, 320), (320, 480)):
                m.size = size
                for i in range(3):
                    img = m.render(1_800_000_000 + i / 60)
                    self.assertEqual((img.size, img.mode), (size, "RGB"), m.id)
                self.assertGreater(m.fps(), 0)

    def test_every_view_and_option(self):
        _, modes = setup("views")
        from turmoscreen.modes import arena, opencode, world
        for view in opencode.VIEWS:
            modes["opencode"].cfg["view"] = view
            modes["opencode"].render(time.time())
        for metric in arena.METRICS:
            modes["arena"].cfg["metric"] = metric
            modes["arena"].render(time.time())
        from turmoscreen.modes import tasks
        m, now = modes["tasks"], time.time()
        for line in ("One today !!! #a ~30m > x > y", "Two tomorrow 5pm", "Three", "Four in 3 weeks", "Five 1 jan"):
            m.book.add(line)
        m.book.start(m.book.tasks[0]["id"])
        for view in tasks.VIEWS:
            for theme_name in tasks.THEMES:
                for size in ((480, 320), (320, 480)):
                    m.cfg.update(view=view, theme=theme_name)
                    m.size = size
                    m.render(now)
        m.cfg["view"] = "mission"
        for t in list(m.book.tasks):  # five launches one after another, then the empty pad
            m.book.complete(t["id"], now)
        for i in range(200):
            m.render(now + i / 10)
        self.assertEqual((m._launch, m._queue, m.book.count_today(now)), (None, [], 5))
        w = modes["world"]
        for season in world.SEASONS:
            for weather in world.WEATHERS:
                w.cfg.update(season=season, weather=weather)
                for hour in range(0, 24, 5):
                    w.render(1_800_000_000 + hour * 3600)

    def test_settings_panels(self):
        _, modes = setup("panels")
        panels = [m.build_settings() for m in modes.values()]
        self.assertEqual(len(panels), len(modes))
        for w in panels:  # Qt wants its widgets gone before the application object
            w.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_damaged_settings(self):
        path = Path(HOME) / "damaged.json"
        path.write_text(json.dumps({"transition": 5, "spotlight": [], "alerts": {"min_seconds": "x"}, "modes": {
            "gif": {"fit": "smooth", "motion": 3}, "world": {"season": 7}, "opencode": {"view": "nope"},
            "rain": {"palette": "?"}, "arena": {"metric": "?"}, "reef": {"most": "many"},
            "tasks": {"view": "?", "tasks": [1, {"text": "ok", "due": 5}], "history": {"x": 1}, "sort": 4, "xp": "9"}}}))
        modes = create_modes(Settings(path))
        self.assertEqual(modes["gif"].cfg["fit"], "smart")
        for m in modes.values():
            m.render(time.time())


class Running(unittest.TestCase):
    """The real engine with an emulated panel."""

    def start(self, name, **data):
        self.panels = []

        def plug(_):
            self.panels.append(FakePanel(cmd_ms=0.05, packet_ms=0.03))
            return self.panels[-1]
        eng.TuringScreen._open_serial = plug
        self.st, self.modes = setup(name, **data)
        self.engine = eng.Engine(self.modes, self.st)
        self.switched = []
        self.engine.modeChanged.connect(self.switched.append, Qt.ConnectionType.DirectConnection)
        self.addCleanup(self.engine.stop)
        self.engine.start()
        self.engine.connect_port("fake")
        self.assertTrue(until(lambda: self.engine.screen is not None))

    def test_the_picture_reaches_the_panel(self):
        self.start("picture", mode="message", orientation="portrait")
        self.modes["message"].cfg.update(shine=False, text="Hi")
        from turmoscreen.device import to_rgb565
        own = setup("picture-want")[1]["message"]  # not the engine's: a mode may only be drawn by one thread
        own.cfg.update(shine=False, text="Hi")
        own.size = (320, 480)
        want = to_rgb565(own.render(0), True)
        self.assertTrue(until(lambda: (self.panels[-1].fb == want).all()))

    def test_unplugged_while_nothing_moves(self):
        self.start("unplug", mode="message")
        self.modes["message"].cfg["shine"] = False
        time.sleep(0.5)
        self.panels[0].dead = True
        self.assertTrue(until(lambda: len(self.panels) == 2 and self.engine.screen is not None, 12))

    def test_banner_and_spotlight(self):
        self.start("spot", mode="message", spotlight={"enabled": True, "hold": 1}, alerts={"enabled": True, "min_seconds": 5})
        m = self.modes["opencode"]
        busy, done = [True], [[(9, "opencode is done", "x", (1, 2, 3))], [(2, "too short", "", (0, 0, 0))]]
        m.busy = lambda now: busy[0]
        m.take_finished = lambda: done.pop(0) if done else []
        self.assertTrue(until(lambda: self.switched == ["opencode"]))
        self.assertEqual(self.engine._banner[0], "opencode is done")
        busy[0] = False
        self.assertTrue(until(lambda: self.switched == ["opencode", "message"]))

    def test_window(self):
        from turmoscreen.gui import GALLERY_PAGE, SCREEN_PAGE, MainWindow
        self.start("window", mode="clock")
        win = MainWindow(self.engine, self.modes, self.st)
        self.assertFalse(self.engine.preview, "hidden window: no preview")
        win.show()
        self.assertTrue(until(lambda: win.preview._img is not None))
        for m in self.modes:
            win.select_mode(m)
            self.assertIs(win.stack.currentWidget(), win.panels[m])
        self.assertTrue(until(lambda: self.engine.mode.id == list(self.modes)[-1]))
        seen = set()
        self.engine.thumbReady.connect(lambda mid, _: seen.add(mid))
        win._go(GALLERY_PAGE)
        self.assertTrue(until(lambda: len(seen) == len(MODE_CLASSES) - 1, 15), f"only {sorted(seen)}")
        win._go(SCREEN_PAGE)
        self.assertEqual(self.engine.mode.id, self.st["mode"])
        win.search.setText("aquarium")
        win._pick_first()
        self.assertEqual(self.st["mode"], "reef")
        win._step(1)
        self.assertEqual(self.st["mode"], "orbit")
        labels = [c[1] for c in win._commands()]
        self.assertEqual(len(labels), len(set(labels)))
        self.engine.set_mode("tasks")
        win._engine_changed_mode("tasks")
        self.assertIs(win.stack.currentWidget(), win.panels["tasks"])
        win.hide()
        self.assertFalse(self.engine.preview)
        win.tray.hide()
