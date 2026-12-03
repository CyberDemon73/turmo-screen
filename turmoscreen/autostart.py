"""Start Turmo Screen at login: Windows Run key, macOS LaunchAgent, Linux XDG autostart."""
import os
import sys
from pathlib import Path

NAME = "TurmoScreen"
LABEL = "app.turmoscreen.manager"


def command():
    """Argument list that launches the app hidden in the tray."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--hidden"]
    exe = Path(sys.executable)
    if sys.platform == "win32" and exe.with_name("pythonw.exe").exists():
        exe = exe.with_name("pythonw.exe")
    launcher = Path(__file__).resolve().parent.parent / "turmoscreen_app.py"
    return [str(exe), str(launcher), "--hidden"]


def _mac_plist():
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _linux_desktop():
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "autostart" / "turmo-screen.desktop"


def _quote_windows(cmd):
    return " ".join(f'"{c}"' if " " in c else c for c in cmd)


def _quote_desktop(cmd):
    """Exec= value per the Desktop Entry spec: quoted arguments, escaped specials, literal % doubled."""
    out = []
    for arg in cmd:
        if not arg or any(c in arg for c in " \t\n\"'\\><~|&;$*?#()`"):
            arg = '"' + "".join("\\" + c if c in '"`$\\' else c for c in arg) + '"'
            arg = arg.replace("\\", "\\\\")  # the file format itself also unescapes backslashes
        out.append(arg.replace("%", "%%"))
    return " ".join(out)


def is_enabled():
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                winreg.QueryValueEx(k, NAME)
                return True
        except OSError:
            return False
    if sys.platform == "darwin":
        return _mac_plist().exists()
    return _linux_desktop().exists()


def set_enabled(enabled):
    cmd = command()
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                            winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, _quote_windows(cmd))
            else:
                try:
                    winreg.DeleteValue(k, NAME)
                except OSError:
                    pass
    elif sys.platform == "darwin":
        import plistlib
        p = _mac_plist()
        if enabled:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "wb") as f:
                plistlib.dump({"Label": LABEL, "ProgramArguments": cmd, "RunAtLoad": True}, f)
        elif p.exists():
            p.unlink()
    else:
        p = _linux_desktop()
        if enabled:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(
                f"[Desktop Entry]\nType=Application\nName=Turmo Screen\n"
                f"Comment=Manager for USB smart screens\n"
                f"Exec={_quote_desktop(cmd)}\n"
                f"Icon=turmoscreen\n"
                f"Terminal=false\n"
                f"StartupWMClass={NAME}\n"
                f"X-GNOME-Autostart-enabled=true\n",
                encoding="utf-8",
            )
        elif p.exists():
            p.unlink()


def refresh():
    """Re-point an existing login entry at this install, so it survives the app folder being moved.
    Only a built app does this; running from source must not take over the entry."""
    if getattr(sys, "frozen", False) and is_enabled():
        set_enabled(True)
