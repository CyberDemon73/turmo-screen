"""Pack the app that build.py made into the file people download.

  Windows: TurmoScreen-<version>-windows-setup.exe   (needs Inno Setup)
  macOS:   TurmoScreen-<version>-mac-<processor>.dmg
  Linux:   TurmoScreen-<version>-linux-debian-ubuntu.deb and -linux-other.tar.gz

Usage:  python pack.py      (after build.py; the files land in out/)
"""
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

from turmoscreen import __version__

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
NAME = f"TurmoScreen-{__version__}"
SITE = "https://github.com/CyberDemon73/turmo-screen"
DESCRIPTION = 'Manager for 3.5" USB smart screens'
# what PyInstaller leaves to the system
NEEDS = ("libc6 (>= 2.35), libdrm2, libegl1, libgl1, libwayland-client0, libwayland-cursor0, libwayland-egl1, "
         "libwayland-server0, libxcb1")
CONTROL = f"""Package: turmo-screen
Version: {__version__}
Architecture: amd64
Maintainer: Turmo Screen <{SITE}/issues>
Section: utils
Priority: optional
Homepage: {SITE}
Depends: {NEEDS}
Recommends: fonts-dejavu-core, udev
Installed-Size: %d
Description: {DESCRIPTION}
 Shows AI agents, tasks, work and your own scripts on a USB smart screen.
"""
DESKTOP = """[Desktop Entry]
Type=Application
Name=Turmo Screen
GenericName=USB Smart Screen Manager
Comment=Manager for 3.5" USB smart screens
Exec=/opt/turmo-screen/TurmoScreen
Icon=turmoscreen
Terminal=false
Categories=Utility;HardwareSettings;
StartupWMClass=TurmoScreen
Keywords=screen;usb;turing;monitor;dashboard;
"""
# an attached screen gets its permission at once, without plugging it in again
RELOAD = """#!/bin/sh
set -e
if [ -d /run/udev ]; then
    udevadm control --reload || true
    udevadm trigger --subsystem-match=tty || true
fi
"""


def windows():
    folders = [Path(os.environ[v]) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA") if v in os.environ]
    found = [p for f in folders for p in (*f.glob("Inno Setup */ISCC.exe"), *f.glob("Programs/Inno Setup */ISCC.exe"))]
    if not found:
        sys.exit("Inno Setup is missing: https://jrsoftware.org/isdl.php")
    shutil.copy(ROOT / "LICENSE", ROOT / "dist" / "TurmoScreen")
    subprocess.check_call([str(found[-1]), "/Q", f"/DVersion={__version__}", f"/O{OUT}", f"/F{NAME}-windows-setup",
                           str(ROOT / "windows" / "setup.iss")])


def mac():
    folder = ROOT / "build" / "dmg"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    subprocess.check_call(["ditto", str(ROOT / "dist" / "Turmo Screen.app"), str(folder / "Turmo Screen.app")])
    (folder / "Applications").symlink_to("/Applications")  # drag the app here
    image = OUT / f"{NAME}-mac-{'apple-silicon' if platform.machine() == 'arm64' else 'intel'}.dmg"
    for left in range(4, -1, -1):  # "Resource busy" goes away by itself
        if subprocess.call(["hdiutil", "create", "-quiet", "-ov", "-volname", "Turmo Screen", "-format", "UDZO",
                            "-srcfolder", str(folder), str(image)]) == 0:
            return
        if left:
            time.sleep(5)
    sys.exit("hdiutil could not make the disk image")


def linux():
    from turmoscreen.draw import app_icon_image

    app, rules = ROOT / "dist" / "TurmoScreen", ROOT / "linux" / "70-turmo-screen.rules"
    with tarfile.open(OUT / f"{NAME}-linux-other.tar.gz", "w:gz", compresslevel=6) as t:
        t.add(app, "TurmoScreen")
        for f in (ROOT / "LICENSE", rules):
            t.add(f, f"TurmoScreen/{f.name}")

    os.umask(0o022)
    top = ROOT / "build" / "deb"
    shutil.rmtree(top, ignore_errors=True)
    shutil.copytree(app, top / "opt/turmo-screen", symlinks=True)

    def put(path, content, mode=0o644):
        p = top / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        p.chmod(mode)

    put("usr/lib/udev/rules.d/70-turmo-screen.rules", rules.read_text(encoding="utf-8"))
    put("usr/share/applications/turmo-screen.desktop", DESKTOP)
    put("usr/share/doc/turmo-screen/copyright", (ROOT / "LICENSE").read_text(encoding="utf-8"))
    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        p = top / f"usr/share/icons/hicolor/{size}x{size}/apps/turmoscreen.png"
        p.parent.mkdir(parents=True)
        app_icon_image(size).save(p)
    (top / "usr/bin").mkdir()
    (top / "usr/bin/turmo-screen").symlink_to("/opt/turmo-screen/TurmoScreen")
    used = sum(f.lstat().st_size for f in top.rglob("*") if not f.is_dir())
    put("DEBIAN/control", CONTROL % (used // 1024))
    put("DEBIAN/postinst", RELOAD, 0o755)
    put("DEBIAN/postrm", RELOAD, 0o755)
    subprocess.check_call(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(top),
                           str(OUT / f"{NAME}-linux-debian-ubuntu.deb")])
    shutil.rmtree(top)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    {"win32": windows, "darwin": mac}.get(sys.platform, linux)()
    for f in sorted(OUT.iterdir()):
        print(f"{f.stat().st_size / 1e6:6.1f} MB  {f.name}")
