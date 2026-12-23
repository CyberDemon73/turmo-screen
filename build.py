"""Build a standalone app with PyInstaller.

  Windows: dist/TurmoScreen/TurmoScreen.exe
  macOS:   dist/Turmo Screen.app        (build on a Mac)
  Linux:   dist/TurmoScreen/TurmoScreen  (build on Linux)

Usage:  python build.py      (run inside the project's .venv)
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_FILE_NAME = "Turmo Screen" if sys.platform == "darwin" else "TurmoScreen"


def save_icon(folder):
    """The icon file of this system. Each size is drawn for itself: shrinking the large one blurs the small ones."""
    from turmoscreen.draw import app_icon_image

    if sys.platform == "linux":
        path, sizes = folder / "icon.png", (512,)
    elif sys.platform == "darwin":
        path, sizes = folder / "icon.icns", (1024, 32, 64, 128, 256, 512)
    else:
        path, sizes = folder / "icon.ico", (256, 16, 20, 24, 32, 40, 48, 64, 128)
    first, *others = [app_icon_image(s) for s in sizes]
    more = {"sizes": [(s, s) for s in sizes]} if path.suffix == ".ico" else {}
    first.save(path, append_images=others, **more)
    return path


def main():
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "pyinstaller"])
    sys.path.insert(0, str(ROOT))

    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    icon = save_icon(build)

    args = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--name", APP_FILE_NAME, "--windowed", "--icon", str(icon),
        "--specpath", str(build),  # keep the generated .spec (it holds absolute paths) out of the project root
        "--collect-submodules", "turmoscreen",
        "--add-data", f"{ROOT / 'turmoscreen' / 'cli.py'}{os.pathsep}turmoscreen",  # copied out as the turmo command
        str(ROOT / "turmoscreen_app.py"),
    ]
    if sys.platform == "darwin":
        args[5:5] = ["--osx-bundle-identifier", "app.turmoscreen.manager"]
    subprocess.check_call(args, cwd=ROOT)
    print("\nDone. Output is in", ROOT / "dist")


if __name__ == "__main__":
    main()
