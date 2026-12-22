"""Entry point: python -m turmoscreen"""
import argparse
import getpass
import logging
import sys
import threading

log = logging.getLogger("turmoscreen")


def setup_logging():
    """Log to a small rotating file in the config folder: a windowed build has no console to print to."""
    from logging.handlers import RotatingFileHandler

    from .settings import config_dir

    handlers = []
    try:
        config_dir().mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(config_dir() / "turmoscreen.log", maxBytes=512_000, backupCount=1,
                                            encoding="utf-8"))
    except OSError:
        pass
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers)
    sys.excepthook = lambda *exc: log.error("unhandled error", exc_info=exc)
    threading.excepthook = lambda a: log.error("unhandled error in thread %s", a.thread.name if a.thread else "?",
                                               exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def instance_name():
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    return f"turmoscreen-{user}"


def raise_running_instance():
    """True if another copy is already running (it is asked to show its window)."""
    from PySide6.QtNetwork import QLocalSocket

    sock = QLocalSocket()
    sock.connectToServer(instance_name())
    if not sock.waitForConnected(500):
        return False
    sock.write(b"show")
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def listen_for_other_instances(on_show):
    from PySide6.QtNetwork import QLocalServer

    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    if not server.listen(instance_name()):
        QLocalServer.removeServer(instance_name())  # socket left behind by a crash
        if not server.listen(instance_name()):
            log.warning("single-instance check unavailable: %s", server.errorString())
            return server

    def connected():
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.disconnected.connect(conn.deleteLater)
        on_show()

    server.newConnection.connect(connected)
    return server


def main():
    parser = argparse.ArgumentParser(prog="turmoscreen", description="Manager for 3.5\" USB smart screens")
    parser.add_argument("--hidden", action="store_true", help="start minimized to the tray")
    parser.add_argument("--render", metavar="DIR", help="render a preview PNG of every mode into DIR and exit")
    args = parser.parse_args()

    from PySide6.QtWidgets import QApplication

    from . import APP_NAME, __version__
    from .settings import Settings

    if sys.platform == "win32":
        # Give the app its own taskbar identity; otherwise Windows groups it under python.exe
        # and shows the Python logo instead of our icon.
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TurmoScreen.App")
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setDesktopFileName("turmo-screen")
    from . import theme
    theme.apply(app)

    if not args.render and raise_running_instance():
        return 0  # a second copy would only fight the first one for the serial port

    from .gui import app_icon
    app.setWindowIcon(app_icon())

    from .modes import create_modes

    settings = Settings()
    modes = create_modes(settings)

    if args.render:
        return render_previews(modes, args.render)

    setup_logging()
    log.info("%s %s starting", APP_NAME, __version__)

    from . import autostart, integrations
    from .engine import Engine
    from .gui import MainWindow

    try:
        autostart.refresh()
    except Exception:
        log.exception("could not refresh the login entry")
    try:
        integrations.refresh()
    except Exception:
        log.exception("could not refresh the hooks")

    app.setQuitOnLastWindowClosed(False)
    engine = Engine(modes, settings)
    win = MainWindow(engine, modes, settings)
    server = listen_for_other_instances(win.show_normal)
    engine.start()
    if settings["autoconnect"]:
        win.set_connected_ui(True)
        engine.connect_port(settings["port"])
    if not args.hidden:
        win.show()  # when hidden, the window still appears if no tray turns up (see MainWindow._show_tray)
    code = app.exec()
    server.close()
    engine.stop()
    settings.flush()
    return code


def render_previews(modes, out_dir):
    """Debug helper: save one frame of each mode as PNG."""
    import time
    from pathlib import Path

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for m in modes.values():
        m.activate()
    time.sleep(0.2)
    tokens = modes.get("tokens")
    if tokens is not None:
        deadline = time.time() + 120
        while not tokens.watcher.stats.loaded and time.time() < deadline:
            time.sleep(0.2)
    for mid, m in modes.items():
        m.render(time.time()).save(out / f"{mid}.png")
        print("saved", out / f"{mid}.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
