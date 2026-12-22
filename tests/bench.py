"""How fluid is every mode? Runs the real engine and reports what the link delivered.

    .venv/bin/python tests/bench.py                 all modes, on an emulated panel
    .venv/bin/python tests/bench.py clock reef      only these
    .venv/bin/python tests/bench.py --port auto     on the connected screen (one after the other)
"""
import argparse
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SECONDS = 4.0


def one(mode_id, port, orientation, gif, options=()):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    from tests.fake_panel import FakePanel
    from turmoscreen import engine as E
    from turmoscreen.modes import create_modes
    from turmoscreen.settings import Settings
    if port == "fake":
        E.TuringScreen._open_serial = lambda self: FakePanel(cmd_ms=0.5, packet_ms=0.285)
    st = Settings(Path(tempfile.mkdtemp()) / "settings.json")
    st.data.update(mode=mode_id, orientation=orientation)
    modes = create_modes(st)
    if gif:
        modes["gif"].cfg["paths"] = [gif]
    modes["opencode"].watcher.use_prices = False
    modes[mode_id].cfg.update(o.split("=", 1) for o in options)
    if mode_id == "opencode":
        modes[mode_id].cfg["view"] = "typing"
    if mode_id == "rain":
        modes[mode_id].cfg["words"] = "HELLO"
    if mode_id == "tasks":
        book = modes[mode_id].book
        for line in ("Ship it today 23:59 !!! #work ~60m > one > two", "Reply to emails tomorrow", "Call mom friday !", "Read"):
            book.add(line)
        book.start(book.tasks[0]["id"])
    if mode_id in ("timer", "stopwatch", "focus"):
        m = modes[mode_id]
        (m.start_stop if hasattr(m, "start_stop") else m.toggle if hasattr(m, "toggle") else m.start)()
    eng = E.Engine(modes, st)
    seen, state = [], []
    eng.statsChanged.connect(seen.append, Qt.ConnectionType.DirectConnection)
    eng.statusChanged.connect(lambda s, m: state.append((s, m)), Qt.ConnectionType.DirectConnection)
    eng.preview = False
    t0 = time.perf_counter()
    n = 60
    size = E.logical_size(orientation)
    modes[mode_id].size = size
    modes[mode_id].activate()
    if mode_id in ("gif", "tokens", "opencode", "arena", "reef", "world"):  # these load in the background
        end = time.time() + 25
        while time.time() < end:
            modes[mode_id].render(time.time())
            ready = (not modes["gif"]._loading and modes["gif"]._clips) if mode_id == "gif" else \
                all(modes[i].watcher.stats.loaded for i in ("tokens", "opencode"))
            if ready or (mode_id == "gif" and not gif):
                break
            time.sleep(0.1)
    t0 = time.perf_counter()
    for i in range(n):
        modes[mode_id].render(time.time() + i / 60)
    ms = (time.perf_counter() - t0) / n * 1000
    eng.start()
    eng.connect_port("auto" if port == "auto" else port)
    end = time.time() + 12
    while eng.screen is None and time.time() < end:
        time.sleep(0.05)
    if eng.screen is None:
        print(f"{mode_id:10s} no screen: {state[-1:]}", flush=True)
        eng.stop()
        os._exit(1)
    end = time.time() + 9  # the first full picture, and the GIF once it is planned for this screen
    calm = 0
    while time.time() < end and calm < 10:
        time.sleep(0.1)
        calm = calm + 1 if eng.screen.backlog < 0.02 and not modes["gif"]._loading else 0
    seen.clear()
    time.sleep(SECONDS)
    k = max(1, len(seen))
    r = {key: sum(s[key] for s in seen) / k for key in ("render", "updates", "frames", "load")}
    print(f"{mode_id:10s} draw {ms:5.2f} ms | {r['render']:5.1f} drawn/s  {r['updates']:5.1f} updates/s  "
          f"{r['frames']:5.1f} complete/s  load {r['load'] * 100:3.0f} %", flush=True)
    eng.stop()
    os._exit(0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("modes", nargs="*")
    ap.add_argument("--port", default="fake", help="fake (default), auto or a device")
    ap.add_argument("--orientation", default="landscape")
    ap.add_argument("--gif", default="")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="a setting of the mode, e.g. view=map")
    ap.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.one:
        return one(a.modes[0], a.port, a.orientation, a.gif, a.set)
    from turmoscreen.modes import MODE_CLASSES
    ids = a.modes or [c.id for c in MODE_CLASSES]

    def run(mode_id):
        cmd = [sys.executable, __file__, "--one", mode_id, "--port", a.port, "--orientation", a.orientation]
        r = subprocess.run(cmd + (["--gif", a.gif] if a.gif else []) + [f"--set={o}" for o in a.set],
                           capture_output=True, text=True, timeout=90)
        print(r.stdout.strip() or f"{mode_id}: {r.stderr[-600:]}", flush=True)

    with ThreadPoolExecutor(4 if a.port == "fake" else 1) as pool:
        list(pool.map(run, ids))


if __name__ == "__main__":
    main()
