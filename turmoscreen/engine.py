"""Render loop: runs the active mode on a steady clock (up to 60 Hz), applies the screen settings and hands
the frames to the screen's link thread and to the preview. The GUI talks to it through a command queue.
"""
import collections
import logging
import queue
import sys
import threading
import time
from datetime import datetime

import serial
from PIL import Image, ImageEnhance, ImageOps
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from .device import TRANSITIONS, TuringScreen, auto_port, find_ports, logical_size
from .draw import draw_banner, draw_progress, draw_waiting, draw_waiting_badge, draw_waiting_live, message_image
from .inbox import AGENTS, Bars, Inbox, Waits, rgb, words
from .settings import merged

log = logging.getLogger(__name__)

PICTURE_DEFAULTS = {"warmth": 0, "contrast": 100, "saturation": 100, "grayscale": False, "invert": False,
                    "mirror": False}
NIGHT_DEFAULTS = {"enabled": False, "start": "22:00", "end": "07:00", "action": "dim", "brightness": 10}
CYCLE_DEFAULTS = {"enabled": False, "seconds": 30, "modes": []}  # modes: ids to rotate through; empty = all
CYCLE_MIN_SECONDS = 5
# AI spotlight: jump to the tracker of whichever agent starts working, and back once it has been quiet
SPOTLIGHT_DEFAULTS = {"enabled": False, "hold": 30}
# A banner when an agent finishes a longer run; the whole screen for `takeover` seconds when one waits for an answer
ALERT_DEFAULTS = {"enabled": True, "min_seconds": 20, "waiting": True, "takeover": 90}
GOOD, BAD = (96, 208, 128), (248, 88, 72)
INBOX_SECONDS = 0.25
PREVIEW_HZ = 30.0
BANNER_SECONDS = 7.0
THUMB_SECONDS = 0.12       # while the gallery is open, one thumbnail this often


def pil_to_qimage(img):
    data = img.tobytes("raw", "RGB")
    return QImage(data, img.width, img.height, img.width * 3, QImage.Format.Format_RGB888).copy()


def picture(settings):
    return merged(PICTURE_DEFAULTS, settings.data.get("picture"))


def night(settings):
    return merged(NIGHT_DEFAULTS, settings.data.get("night"))


def cycle(settings):
    return merged(CYCLE_DEFAULTS, settings.data.get("cycle"))


def spotlight(settings):
    return merged(SPOTLIGHT_DEFAULTS, settings.data.get("spotlight"))


def alerts(settings):
    return merged(ALERT_DEFAULTS, settings.data.get("alerts"))


_lut_cache = {}


def adjust(img, p):
    """Software picture controls (the panel itself only has brightness)."""
    w = int(p["warmth"])
    if w:
        if w not in _lut_cache:
            k = abs(w) / 100
            r, g, b = (1, 1 - 0.12 * k, 1 - 0.40 * k) if w > 0 else (1 - 0.40 * k, 1 - 0.12 * k, 1)
            _lut_cache[w] = [int(i * r) for i in range(256)] + [int(i * g) for i in range(256)] + \
                            [int(i * b) for i in range(256)]
        img = img.point(_lut_cache[w])
    if p["contrast"] != 100:
        img = ImageEnhance.Contrast(img).enhance(p["contrast"] / 100)
    if p["saturation"] != 100:
        img = ImageEnhance.Color(img).enhance(p["saturation"] / 100)
    if p["grayscale"]:
        img = ImageOps.grayscale(img).convert("RGB")
    if p["invert"]:
        img = ImageOps.invert(img)
    if p["mirror"]:
        img = ImageOps.mirror(img)
    return img


def in_window(start, end, now):
    """True if the time of day `now` is within [start, end), handling windows across midnight."""
    def mins(s):
        parts = s.split(":")
        if len(parts) != 2:
            return -1
        try:
            h, m = int(parts[0]), int(parts[1])
        except ValueError:
            return -1
        return h * 60 + m
    s, e, n = mins(start), mins(end), now.hour * 60 + now.minute
    if s < 0 or e < 0:
        return False
    return s <= n < e if s <= e else (n >= s or n < e)


class Engine(QObject):
    frameReady = Signal(QImage)
    statusChanged = Signal(str, str)   # state: disconnected | connecting | connected | error ; message
    statsChanged = Signal(dict)        # see _emit_stats
    modeChanged = Signal(str)          # the engine moved to another mode by itself (auto-rotate, spotlight)
    thumbReady = Signal(str, QImage)   # a gallery thumbnail of a mode
    modeWanted = Signal(str)           # another program asks for a mode (turmo --mode)

    def __init__(self, modes, settings):
        super().__init__()
        self.modes = modes
        self.settings = settings
        self.mode = modes.get(settings["mode"]) or next(iter(modes.values()))
        self.screen = None
        self.want_port = None      # None = stay disconnected; "auto" or a device path
        self.orientation = settings["orientation"]
        self.brightness = settings["brightness"]
        self.user_power = True
        self.paused = False
        self.preview = True        # is anyone looking at the preview?
        self._applied = None       # (power_on, brightness) currently on the panel
        self._last_full = time.monotonic()
        self._next_try = 0.0
        self._cycle_mark = time.monotonic()
        self._render_error = None  # (mode id, error text) already logged, so a broken mode logs once
        self._banner = None        # (title, text, color, shown at, until)
        self._waiting = collections.deque(maxlen=5)  # banners that come after it
        self.inbox, self.waits, self.bars = Inbox(), Waits(), Bars()  # what other programs tell us
        self._inbox_due = 0.0
        self._takeover = 0.0       # until when a waiting agent has the whole screen
        self._wait_picture = None  # (key, picture)
        self._demo = None
        self._spot_from = None     # mode to return to after the AI spotlight
        self._spot_quiet = 0.0
        self._next_watch = 0.0
        self._thumbs = False
        self._thumb_next = 0.0
        self._thumb_i = 0
        self._mark = None          # link counters at the last statistics report
        self._q = queue.Queue()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="engine", daemon=True)

    # ---------------------------------------------------------------- GUI API
    def start(self):
        # Hand the interpreter over quickly: with the default 5 ms the link thread misses its 16.7 ms slots
        # whenever a frame is being drawn.
        sys.setswitchinterval(0.0002)
        self.mode.activate()
        try:
            self.inbox.open()
        except OSError:
            log.warning("no messages from other programs", exc_info=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=10)
        self.inbox.close()
        for m in self.modes.values():
            m.shutdown()

    def _post(self, *cmd):
        self._q.put(cmd)
        self._wake.set()

    def set_mode(self, mode_id):
        self._post("mode", mode_id)

    def connect_port(self, port):
        self._post("connect", port or "auto")

    def disconnect(self):
        self._post("disconnect")

    def set_brightness(self, value):
        self._post("brightness", int(value))

    def set_orientation(self, orientation):
        self._post("orientation", orientation)

    def screen_power(self, on):
        self._post("power", bool(on))

    def set_paused(self, paused):
        self._post("pause", bool(paused))

    def redraw(self):
        self._post("redraw")

    def show_black(self):
        self._post("black")

    def reboot_screen(self):
        self._post("reboot")

    def banner(self, title, text="", color=(217, 119, 87)):
        """Show a notice on the screen for a few seconds, over whatever is running."""
        self._post("banner", title, text, tuple(color))

    def dismiss(self):
        """Forget the agents that wait for an answer."""
        self._post("dismiss")

    def show_waiting_demo(self):
        self._post("waiting_demo")

    def set_gallery(self, on):
        self._post("gallery", bool(on))

    # ---------------------------------------------------------------- thread
    def _close(self):
        if self.screen is not None:
            self.screen.close()
            self.screen = None
        self._applied = None

    def _switch(self, mode_id):
        new = self.modes.get(mode_id)
        self._cycle_mark = time.monotonic()
        if new is None or new is self.mode:
            return False
        self.mode.deactivate()
        self.mode = new
        new.activate()
        self._transition()
        return True

    def _transition(self, kind=None):
        if self.screen is not None:
            kind = kind or self.settings["transition"]
            self.screen.transition(kind if kind in TRANSITIONS else "smart")

    def _auto_rotate(self, t0):
        c = cycle(self.settings)
        if not c["enabled"] or self._spot_from is not None:
            self._cycle_mark = t0
            return
        if t0 - self._cycle_mark < max(CYCLE_MIN_SECONDS, c["seconds"]):
            return
        ids = [m for m in c["modes"] if m in self.modes] or list(self.modes)
        nxt = ids[(ids.index(self.mode.id) + 1) % len(ids)] if self.mode.id in ids else ids[0]
        if self._switch(nxt):
            self.modeChanged.emit(nxt)

    def _notify(self, title, text, color):
        """A banner now, or after the one that is showing."""
        t = time.monotonic()
        if self._banner is not None and t < self._banner[4]:
            self._waiting.append((title, text, color))
        else:
            self._banner = (title, text, color, t, t + BANNER_SECONDS)

    def _hear(self, t0):
        """Messages from other programs, and agents that got their answer."""
        if t0 < self._inbox_due:
            return
        self._inbox_due = t0 + INBOX_SECONDS
        now, jobs = time.time(), self.modes.get("jobs")
        for m in self.inbox.read(now):
            kind = m["kind"]
            if kind in ("wait", "answered"):
                if self.waits.message(m, now):
                    self._takeover = t0 + max(0, float(alerts(self.settings)["takeover"]))
            elif kind == "message":
                if words(m.get("title")):
                    self._notify(words(m["title"]), words(m.get("text"), 120), rgb(m))
            elif kind == "progress":
                done = self.bars.message(m, now)
                if done:
                    title, text, failed = done
                    self._notify(f"{title} {'failed' if failed else 'done'}", text, BAD if failed else GOOD)
            elif kind == "ended" and jobs:
                self._notify(*jobs.run_ended(m, now))
            elif kind == "task" and "tasks" in self.modes:
                text = words(m.get("text"), 300)
                if text and self.modes["tasks"].book.add(text):
                    self._notify("Task added", text, GOOD)
            elif kind == "mode" and m.get("mode") in self.modes:
                self.modeWanted.emit(m["mode"])
        if self.waits.items:
            self.waits.check(now)
        if self.bars.items:
            self.bars.check(now)

    def _watch_agents(self, t0):
        """Once a second: announce agents that finished, and let the spotlight follow the ones that work."""
        if t0 < self._next_watch:
            return
        self._next_watch = t0 + 1.0
        a, spot = alerts(self.settings), spotlight(self.settings)
        trackers = [m for m in self.modes.values() if m.tracks_agent]
        if a["enabled"] or spot["enabled"]:
            for m in trackers:
                m.watch()
        now = time.time()
        for m in trackers:
            for seconds, title, text, color in m.take_finished():
                if a["enabled"] and seconds >= a["min_seconds"]:
                    self._notify(title, text, color)
        for m in self.modes.values():
            for notice in m.take_notices(now):
                self._notify(*notice)
        if not spot["enabled"]:
            self._spot_from = None
            return
        busy = [m.id for m in trackers if m.busy(now)]
        if busy:
            self._spot_quiet = t0
            want = "arena" if len(busy) > 1 and "arena" in self.modes else busy[0]
            if self._spot_from is None and self.mode.id != want and not self.mode.shows_agents:
                home = self.mode.id
                if self._switch(want):
                    self._spot_from = home
                    self.modeChanged.emit(want)
        elif self._spot_from is not None and t0 - self._spot_quiet >= spot["hold"]:
            home, self._spot_from = self._spot_from, None
            if self._switch(home):
                self.modeChanged.emit(home)

    def _render_thumb(self, t0, size):
        """One gallery thumbnail per call, on this thread, because modes are not safe to render from two."""
        self._thumb_next = t0 + THUMB_SECONDS
        ids = [m for m in self.modes if m != self.mode.id]
        mid = ids[self._thumb_i % len(ids)]
        self._thumb_i += 1
        m = self.modes[mid]
        m.size = size
        try:
            if m.tracks_agent:
                m.watch()
            img = m.render(time.time())
        except Exception:
            log.debug("no thumbnail for %s", mid, exc_info=True)
            return
        self.thumbReady.emit(mid, pil_to_qimage(img.resize((size[0] // 2, size[1] // 2), Image.BILINEAR)))

    def _handle(self, cmd):
        kind = cmd[0]
        if kind == "mode":
            self._spot_from = None  # the user chose: the spotlight must not switch back
            self._takeover = 0.0
            self._switch(cmd[1])
        elif kind == "banner":
            self._notify(*cmd[1:])
        elif kind == "dismiss":
            self.waits.items.clear()
        elif kind == "waiting_demo":
            now = time.time()
            self.waits.message({"kind": "wait", "agent": "claude", "key": f"demo{now}", "tool": "Bash", "project": "this is a test"})
            self._takeover = time.monotonic() + 8
            self._demo = f"demo{now}"
        elif kind == "gallery":
            self._thumbs = cmd[1]
        elif kind == "connect":
            self._close()
            self.want_port = cmd[1]
            self._next_try = 0.0
        elif kind == "disconnect":
            self.want_port = None
            self._close()
            self.statusChanged.emit("disconnected", "Not connected")
        elif kind == "brightness":
            self.brightness = cmd[1]
        elif kind == "orientation":
            self.orientation = cmd[1]
            if self.screen:
                self.screen.set_orientation(self.orientation)
        elif kind == "power":
            self.user_power = cmd[1]
        elif kind == "pause":
            self.paused = cmd[1]
        elif kind == "redraw":
            if self.screen:
                self.screen.invalidate()
        elif kind == "black":
            if self.screen:
                self.screen.show(Image.new("RGB", logical_size(self.orientation), (0, 0, 0)))
        elif kind == "reboot":
            if self.screen:
                self.screen.reboot()
                self._close()
                self.statusChanged.emit("connecting", "Screen rebooting…")
                self._next_try = time.monotonic() + 6.0

    def _apply_power(self, now):
        """Keep panel power/brightness in line with the user's choice and the night schedule."""
        n = night(self.settings)
        is_night = n["enabled"] and in_window(n["start"], n["end"], now)
        on = self.user_power and not (is_night and n["action"] == "off")
        bright = min(self.brightness, int(n["brightness"])) if is_night and n["action"] == "dim" else self.brightness
        want = (on, bright)
        if self.screen is not None and want != self._applied:
            if on:
                if not self._applied or not self._applied[0]:
                    self.screen.screen_on()
                self.screen.set_brightness(bright)
            else:
                self.screen.screen_off()
            self._applied = want
        return on, is_night

    def _try_open(self):
        port = auto_port() if self.want_port == "auto" else self.want_port
        if port and self.want_port != "auto" and port not in [p[0] for p in find_ports()]:
            port = auto_port() or port  # the system can give a re-plugged screen another name
        if not port:
            self.statusChanged.emit("connecting", "Looking for the screen… (is it plugged in?)")
            return
        self.statusChanged.emit("connecting", f"Connecting to {port}…")
        scr = TuringScreen(port, self.orientation)
        try:
            scr.open()
        except (serial.SerialException, OSError) as e:
            scr.close()
            msg = str(e)
            if "denied" in msg.lower() or "busy" in msg.lower() or "permission" in msg.lower():
                msg = f"{port} is busy or not permitted (another program using it?)"
            self.statusChanged.emit("error", msg)
            return
        self.screen = scr
        for m in self.modes.values():
            m.link = (scr.cmd_ms, scr.packet_ms)
        self._applied = None
        self._last_full = time.monotonic()
        self.statusChanged.emit("connected", f"Connected · {port}")

    def _emit_stats(self, now, rendered, is_night, on):
        scr, prev = self.screen, self._mark
        totals = (scr, now, scr.slots, scr.frames, scr.bytes_sent, scr.busy_ms) if scr else (None, now, 0, 0, 0, 0)
        self._mark = totals
        same = prev is not None and prev[0] is scr
        dt = max(0.001, now - prev[1]) if same else 1.0
        rate = [(b - a) / dt if same else 0.0 for a, b in zip(prev[2:], totals[2:])] if prev else [0.0] * 4
        self.statsChanged.emit({
            "render": rendered / dt,                        # frames drawn per second
            "updates": rate[0], "frames": rate[1],          # link slots sent, frames that arrived complete
            "kbps": rate[2] / 1024, "load": min(1.0, rate[3] / 1000),
            "backlog": scr.backlog if scr else 0.0,
            "total_mb": totals[4] / 2**20,
            "speed": 64 / 1.024 / scr.packet_ms if scr else 0.0,
            "model": scr.model if scr else "", "port": scr.port if scr else "",
            "paused": self.paused, "night": is_night, "power": on,
        })

    def _render(self, size):
        mode = self.mode
        mode.size = size
        wait = self._waiting_now()
        big = wait is not None and time.monotonic() < self._takeover
        try:
            img = self._draw_wait(wait, size) if big else mode.render(time.time())
            if img.size != size:
                img = img.resize(size)
            img = adjust(img, picture(self.settings))
            self._render_error = None
        except Exception as e:
            if self._render_error != (mode.id, repr(e)):
                self._render_error = (mode.id, repr(e))
                log.exception("mode %s failed to render", mode.id)
            img = message_image(f"{mode.name} failed", str(e)[:80], size=size)
        if wait is not None and not big:
            img = draw_waiting_badge(img, wait.agent, len(self.waits.items), time.time())
        bar = self.bars.current
        if bar and not big:
            img = draw_progress(img, bar["title"], bar["percent"], bar["color"], len(self.bars.items) - 1)
        if self._banner is not None:
            title, text, color, start, until = self._banner
            t = time.monotonic()
            if t >= until:
                self._banner = None
                if self._waiting:
                    self._notify(*self._waiting.popleft())
            else:
                img = draw_banner(img, title, text, color, (until - t) / (until - start))
        return img

    def _waiting_now(self):
        """The agent whose question should be on the screen, or None."""
        if self._demo and time.monotonic() >= self._takeover:  # a test ends by itself
            self.waits.items.pop(self._demo, None)
            self._demo = None
        return self.waits.current if self.waits.items and alerts(self.settings)["waiting"] else None

    def _draw_wait(self, w, size):
        more, now = len(self.waits.items) - 1, time.time()
        key = (w.key, more, size)
        if self._wait_picture is None or self._wait_picture[0] != key:
            self._wait_picture = (key, draw_waiting(size, w.agent, AGENTS[w.agent], w.reason, w.project, more))
        return draw_waiting_live(self._wait_picture[1], w.agent, now, max(0, now - w.at))

    def _period(self):
        try:
            cap = max(1, int(self.settings["max_fps"] or 60))
            fps = float(self.mode.fps() or 2.0)
            if self._banner is not None:
                fps = max(fps, 30.0)
            if self.waits.items or self.bars.items:
                fps = 60.0 if time.monotonic() < self._takeover else max(fps, 4.0)
            return max(1.0 / max(0.5, fps), 1.0 / cap)
        except Exception:
            return 0.5

    def _pause(self, until):
        """Wait for the next frame. True if a command came in meanwhile. On Windows waiting for an event ends up to
        16 ms late, a whole frame, so the last part is a plain sleep, which is exact."""
        coarse = until - time.monotonic() - (0.02 if sys.platform == "win32" else 0)
        if coarse > 0 and self._wake.wait(coarse):
            return True
        rest = until - time.monotonic()
        if rest > 0:
            time.sleep(rest)
        return self._wake.is_set()

    def _run(self):
        rendered, mark, due, preview_due = 0, time.monotonic(), time.monotonic(), 0.0
        is_night, on = False, True
        self.statusChanged.emit("disconnected", "Not connected")
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                while True:
                    self._handle(self._q.get_nowait())
            except queue.Empty:
                pass
            except (serial.SerialException, OSError) as e:
                self._close()
                self.statusChanged.emit("error", str(e))
            except Exception:
                log.exception("command failed")

            for step in (self._auto_rotate, self._hear, self._watch_agents):
                try:
                    step(t0)
                except Exception:
                    log.exception("%s failed", step.__name__)

            if self.want_port and self.screen is None and t0 >= self._next_try:
                self._try_open()
                if self.screen is None:
                    self._next_try = t0 + 3.0

            size = logical_size(self.orientation)
            img = self._render(size)
            wish = self.mode.take_transition()
            if wish:
                self._transition(wish)

            on, is_night = True, False
            if self.screen is not None:
                try:
                    on, is_night = self._apply_power(datetime.now())
                    refresh = float(self.settings["refresh_minutes"] or 0)
                    if refresh and t0 - self._last_full >= refresh * 60:
                        self.screen.invalidate()
                        self._last_full = t0
                    self.screen.tolerance = 1 if self.settings["skip_invisible"] else 0
                    if self.screen.dither != bool(self.settings["dither"]):
                        self.screen.dither = bool(self.settings["dither"])
                        self.screen.invalidate()  # repaint everything in the new style
                    if on and not self.paused:
                        self.screen.show(img)
                    else:
                        self.screen.check()
                except (serial.SerialException, OSError) as e:
                    log.warning("screen lost: %s", e)
                    self._close()
                    self.statusChanged.emit("error", f"Screen lost: {e}. Retrying…")
                    self._next_try = time.monotonic() + 2.0

            if self.preview and t0 >= preview_due:
                preview_due = max(preview_due + 1 / PREVIEW_HZ, t0)
                self.frameReady.emit(pil_to_qimage(img))
            if self._thumbs and t0 >= self._thumb_next:
                self._render_thumb(t0, size)
            rendered += 1
            now = time.monotonic()
            if now - mark >= 1.0:
                self._emit_stats(now, rendered, is_night, on)
                rendered, mark = 0, now

            # A fixed grid of due times, so small delays don't add up and 60 Hz really is 60 Hz.
            period = self._period()
            due = max(due + period, now - period)
            if self._thumbs:
                due = min(due, now + THUMB_SECONDS)
            if due > now and self._pause(due):
                due = time.monotonic()  # woken by a command: draw right away
            self._wake.clear()
        self._close()
