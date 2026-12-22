"""Helpers for modes that look things up in the background: a repeating worker and safe ways to run a program."""
import logging
import os
import signal
import subprocess
import sys
import threading
import time

log = logging.getLogger(__name__)


class Poller:
    """Calls `fn` every `interval()` seconds on its own thread, from start() until stop()."""

    def __init__(self, fn, interval):
        self._fn, self._interval = fn, interval
        self._lock = threading.Lock()
        self._stop = None      # the running thread's own stop signal; None when it is not running
        self._wake = threading.Event()

    @property
    def running(self):
        return self._stop is not None

    def start(self):
        with self._lock:
            if self._stop is None:
                self._stop = threading.Event()
                threading.Thread(target=self._run, args=(self._stop,), daemon=True).start()

    def stop(self):
        with self._lock:
            if self._stop is not None:
                self._stop.set()
                self._stop = None
                self._wake.set()

    def poke(self):
        """Do the next round now."""
        self._wake.set()

    def _run(self, stop):
        while not stop.is_set():
            self._wake.clear()
            try:
                self._fn()
            except Exception:  # one bad round must not end the watching
                log.warning("background check failed", exc_info=True)
            if not stop.is_set():
                self._wake.wait(max(0.2, self._interval()))


def clean_env(**extra):
    """The environment for other programs: without the library path of the packaged app, which breaks them."""
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if original:
            env["LD_LIBRARY_PATH"] = original
    env.update(extra)
    return env


def kill_tree(p):
    """End a program started by run(), with everything it started."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, timeout=10,
                           creationflags=0x08000000)
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass


def run(cmd, timeout, limit=65536, shell=False, errors=True, env=None, started=None):
    """Run a program and read at most `limit` bytes of what it prints: (exit code, text, None | "timeout" | "cut").
    started(process) is called once it runs, so the caller can end it early."""
    own = {"creationflags": 0x08000000} if sys.platform == "win32" else {"start_new_session": True}
    p = subprocess.Popen(cmd, shell=shell, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT if errors else subprocess.DEVNULL, env=env or clean_env(), **own)
    if started:
        started(p)
    note = []

    def late():
        note.append("timeout")
        kill_tree(p)
    timer = threading.Timer(timeout, late)
    timer.daemon = True
    timer.start()
    data = b""
    try:
        while True:
            chunk = p.stdout.read1(min(65536, limit + 1 - len(data)))
            if not chunk:
                break
            data += chunk
            if len(data) > limit:
                note.append("cut")
                kill_tree(p)
                break
        p.wait()
    finally:
        timer.cancel()
        p.stdout.close()
    return p.returncode, data[:limit].decode("utf-8", "replace"), note[0] if note else None


class Every:
    """True at most once per `seconds`."""

    def __init__(self, seconds):
        self.seconds, self._next = seconds, 0.0

    def due(self):
        now = time.monotonic()
        if now < self._next:
            return False
        self._next = now + self.seconds
        return True
