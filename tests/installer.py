"""Install the file that pack.py made, use the app from where it was installed, and remove it again.
Only for the build machines on GitHub: it changes the computer.   python tests/installer.py"""
import glob
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def use(program):
    window = ["xvfb-run", "-a"] if sys.platform == "linux" else []
    subprocess.check_call([*window, sys.executable, str(ROOT / "tests" / "packaged.py"), str(program)], cwd=ROOT)


def download(end):
    f, = glob.glob(str(ROOT / "out" / f"*{end}"))
    print("installing", os.path.basename(f), flush=True)
    return f


def windows():
    import winreg

    run = r"Software\Microsoft\Windows\CurrentVersion\Run"
    setup, folder = download("setup.exe"), Path(os.environ["LOCALAPPDATA"], "Programs", "Turmo Screen")
    menu = Path(os.environ["APPDATA"], r"Microsoft\Windows\Start Menu\Programs\Turmo Screen.lnk")
    quiet = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
    subprocess.run([setup, *quiet], check=True, timeout=300)
    assert menu.exists(), "not in the Start menu"
    use(folder / "TurmoScreen.exe")
    leftover = folder / "_internal" / "old.txt"
    leftover.write_text("from the version before")
    old = subprocess.Popen([str(folder / "TurmoScreen.exe"), "--hidden"])
    time.sleep(8)
    subprocess.run([setup, *quiet], check=True, timeout=300)  # an update while it runs in the tray
    assert old.wait(20) is not None and not leftover.exists(), "the update left the old version behind"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, run) as k:
        winreg.SetValueEx(k, "TurmoScreen", 0, winreg.REG_SZ, "test")
    subprocess.run([str(folder / "unins000.exe"), *quiet], check=True, timeout=300)
    end = time.time() + 60
    while (folder.exists() or menu.exists()) and time.time() < end:
        time.sleep(1)
    assert not folder.exists() and not menu.exists(), "removing it left something behind"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run) as k:
        try:
            winreg.QueryValueEx(k, "TurmoScreen")
        except FileNotFoundError:
            return
    raise AssertionError("it would still start at login")


def mac():
    image, place, app = download(".dmg"), ROOT / "build" / "volume", Path("/Applications/Turmo Screen.app")
    subprocess.check_call(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(place), image])
    try:
        assert sorted(p.name for p in place.iterdir() if p.name[0] != ".") == ["Applications", "Turmo Screen.app"]
        assert os.readlink(place / "Applications") == "/Applications"
        subprocess.check_call(["ditto", str(place / app.name), str(app)])
    finally:
        subprocess.call(["hdiutil", "detach", "-force", str(place)])
    subprocess.check_call(["codesign", "--verify", "--deep", "--strict", str(app)])  # whole, though not by a known developer
    use(app / "Contents" / "MacOS" / "Turmo Screen")
    shutil.rmtree(app)


def linux():
    subprocess.check_call(["sudo", "apt-get", "install", "-yq", download(".deb")])
    use("/usr/bin/turmo-screen")
    subprocess.check_call(["desktop-file-validate", "/usr/share/applications/turmo-screen.desktop"])
    subprocess.check_call(["udevadm", "verify", "/usr/lib/udev/rules.d/70-turmo-screen.rules"]
                          if subprocess.call(["udevadm", "verify", "--help"], stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL) == 0 else ["true"])
    subprocess.check_call(["sudo", "apt-get", "remove", "-yq", "turmo-screen"])
    left = [p for p in ("/opt/turmo-screen", "/usr/bin/turmo-screen", "/usr/lib/udev/rules.d/70-turmo-screen.rules")
            if os.path.lexists(p)]
    assert not left, left
    folder = ROOT / "build" / "other"
    folder.mkdir(parents=True)
    subprocess.check_call(["tar", "-xzf", download(".tar.gz"), "-C", str(folder)])
    assert (folder / "TurmoScreen" / "70-turmo-screen.rules").exists()
    use(folder / "TurmoScreen" / "TurmoScreen")


if __name__ == "__main__":
    if not os.environ.get("GITHUB_ACTIONS"):
        sys.exit(__doc__)
    {"win32": windows, "darwin": mac}.get(sys.platform, linux)()
    print("the download works")
