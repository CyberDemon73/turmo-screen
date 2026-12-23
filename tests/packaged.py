"""Try an app that build.py made, in an empty home of its own:  python tests/packaged.py [program]"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.home import HOME  # noqa: E402, I001
from turmoscreen import __version__, cli  # noqa: E402
from turmoscreen.settings import config_dir  # noqa: E402

DEFAULT = {"win32": "dist/TurmoScreen/TurmoScreen.exe", "darwin": "dist/Turmo Screen.app/Contents/MacOS/Turmo Screen"}
APP = str(Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / DEFAULT.get(sys.platform, "dist/TurmoScreen/TurmoScreen")).resolve())
MODES = 24


def until(check, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.2)
    return False


def saved():
    try:
        return json.loads((config_dir() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def session(platform):
    """Start it, talk to it with the turmo command, stop it."""
    config_dir().mkdir(parents=True, exist_ok=True)
    (config_dir() / "settings.json").write_text(json.dumps({"autoconnect": False, "mode": "clock"}))
    env = dict(os.environ, TMPDIR=HOME)  # a copy that is already running on this computer must not answer
    env.pop("QT_QPA_PLATFORM")
    if platform:
        env["QT_QPA_PLATFORM"] = platform
    box = cli.inbox_dir()
    Path(box, "app.pid").unlink(missing_ok=True)
    p = subprocess.Popen([APP], env=env)
    try:
        assert until(lambda: os.path.exists(os.path.join(box, "app.pid"))), "it did not start"
        for args in (["hello"], ["--task", "call mom tomorrow 5pm"], ["--mode", "devices"], ["--progress", "40", "dump"]):
            subprocess.run([sys.executable, "-I", cli.__file__, *args], env=env, check=True)
        assert until(lambda: saved().get("mode") == "devices" and saved()["modes"]["tasks"]["tasks"]), "it did not listen"
        assert until(lambda: os.listdir(box) == ["app.pid"], 10), "messages were left behind"
        time.sleep(3)
        assert p.poll() is None, f"it ended with {p.returncode}"
    finally:
        p.terminate()
        p.wait(20)
    text = (config_dir() / "turmoscreen.log").read_text(encoding="utf-8")
    print(text)
    assert f"{__version__} starting" in text and "ERROR" not in text, "see the log above"


if __name__ == "__main__":
    pictures = Path(HOME) / "pictures"
    subprocess.run([APP, "--render", str(pictures)], check=True, timeout=120)
    drawn = {f.stem for f in pictures.iterdir()}
    print(len(drawn), "modes drawn:", *sorted(drawn))
    assert len(drawn) == MODES
    session("offscreen")
    session("")  # with the real window system
    print("the packaged app works")
