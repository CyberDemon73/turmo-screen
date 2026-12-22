"""Driver for 3.5" Turing-style USB smart screens (revision A protocol, 320x480 panel).

Frames are drawn at the logical size of the chosen orientation (480x320 landscape or 320x480 portrait)
and rotated in software. What the hardware allows, measured on a real panel (CH552T, USB full speed):

* One 64-byte USB packet takes ~0.285 ms, whatever is in it: ~3500 packets/s, ~220 KB/s, so a full
  repaint takes ~1.4 s. No software can change that, only send less.
* Every rectangle costs a command on top (~0.1 ms on a PC, ~0.45 ms through a virtual machine's USB).
* The firmware tells commands from pixels by packet length: a packet of exactly 6 bytes is a command,
  anything else is pixel data. A command must therefore be its own write, and padded commands are ignored.
* HELLO is answered in order, so it works as a receipt: "everything before this has been drawn".

So the link runs as a closed loop. The app publishes frames; a link thread compares the *newest* one with
what the panel shows and sends the most visible differences that fit in one 1/60 s slot, then a receipt
request. Old frames are never queued: motion stays at 60 updates per second however much is changing, and
whatever did not fit follows in the next slots, drawn from the frame that is current by then.
"""
import collections
import logging
import sys
import threading
import time

import numpy as np
import serial
from serial.tools import list_ports

log = logging.getLogger(__name__)

PANEL_W, PANEL_H = 320, 480
TILE = 4                 # changes are tracked in 4x4 px tiles (32 bytes: half a packet)
FAINT = 16               # tile error up to here (half a colour step per pixel) can wait without being seen
BLOCK = 16               # ... and prioritised in 16x16 px blocks when not everything fits
PACKET = 64
VID, PID = 0x1A86, 0x5722

LINK_HZ = 60.0
SLOT_MS = 1000.0 / LINK_HZ
SLOT_BUDGET_MS = SLOT_MS * 0.86   # leaves room for the receipt and USB jitter; adapts while running
WINDOW = 2                        # unconfirmed slots in flight: keeps the link busy, latency ~2 slots
CMD_MS, PACKET_MS = 0.45, 0.285   # until calibrated
HEARTBEAT = 1.0                   # an idle link is checked this often, so unplugging is noticed
STABLE_SECONDS = 0.25

CMD_HELLO = 69
CMD_RESET = 101
CMD_SCREEN_OFF = 108
CMD_SCREEN_ON = 109
CMD_BRIGHTNESS = 110
CMD_DISPLAY_BITMAP = 197
HELLO = bytes([CMD_HELLO] * 6)

ORIENTATIONS = {
    "reverse_landscape": "Landscape",
    "landscape": "Landscape (flipped)",
    "portrait": "Portrait",
    "reverse_portrait": "Portrait (flipped)",
}

MODELS = {1: 'UsbMonitor 3.5"', 2: 'UsbMonitor 5"', 3: 'UsbMonitor 7"'}


def logical_size(orientation):
    return (PANEL_W, PANEL_H) if "portrait" in orientation else (PANEL_H, PANEL_W)


def is_screen(p):
    return (p.vid == VID and p.pid == PID) or (p.serial_number or "").upper().startswith("USB35INCH")


def find_ports():
    """[(device, description, is_screen)], likely screens first."""
    out = []
    for p in list_ports.comports():
        if sys.platform == "darwin" and p.device.startswith("/dev/tty."):
            continue  # macOS lists each port twice; /dev/cu.* is the one to open
        out.append((p.device, p.description or p.device, is_screen(p)))
    out.sort(key=lambda x: (not x[2], x[0]))
    return out


def auto_port():
    for dev, _, ok in find_ports():
        if ok:
            return dev
    return None


# 4x4 Bayer matrix, as fractions in [0, 1): ordered dithering spreads the rounding error of the
# panel's 5/6/5-bit colour into a fixed fine pattern, so dark gradients don't show bands.
_BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.uint16))
_bayer_cache = {}


def _threshold(h, w):
    if (h, w) not in _bayer_cache:
        _bayer_cache[(h, w)] = np.tile(_BAYER, (h // 4 + 1, w // 4 + 1))[:h, :w]
    return _bayer_cache[(h, w)]


def to_rgb565(img, dither=False):
    """RGB888 (PIL image or uint8 array) -> RGB565. With dither, values between two panel shades are mixed
    in a fixed pattern; colours the panel can show exactly stay exactly the same (no noise on flat areas)."""
    if not isinstance(img, np.ndarray):
        img = np.asarray(img if img.mode == "RGB" else img.convert("RGB"), dtype=np.uint8)
    a = img.astype(np.uint16)
    if not dither:
        return ((a[..., 0] & 0xF8) << 8) | ((a[..., 1] & 0xFC) << 3) | (a[..., 2] >> 3)
    t = _threshold(a.shape[0], a.shape[1])  # integer form of floor(value / step + (t + 0.5) / 16)
    r = np.minimum((a[..., 0] * 2 + t) >> 4, 31)
    g = np.minimum((a[..., 1] * 4 + t) >> 4, 63)
    b = np.minimum((a[..., 2] * 2 + t) >> 4, 31)
    return (r << 11) | (g << 5) | b


_tile_maps = {}


def _tile_map(h, w):
    """For every pixel, the index of its tile."""
    if (h, w) not in _tile_maps:
        y, x = np.mgrid[0:h, 0:w]
        _tile_maps[(h, w)] = (y // TILE * (w // TILE) + x // TILE).astype(np.int32).ravel()
    return _tile_maps[(h, w)]


def tile_error(px, shown, tolerance=0, still=None):
    """How wrong each 4x4 tile of the panel looks: 0 = nothing worth sending, bigger = more visible.

    tolerance = colour steps (RGB565 units) to ignore: 0 = exact; 1 = skip +-1-step changes (dithering noise,
    invisible on this panel). `still` is an older frame: pixels that have not changed since are always exact, so
    small differences are only skipped while an area keeps moving and never stay behind."""
    h, w = px.shape
    shape = (h // TILE, w // TILE)
    idx = np.flatnonzero(px != shown)
    if not len(idx):
        return np.zeros(shape, dtype=np.float32)
    a, b = px.ravel()[idx], shown.ravel()[idx]
    dr = np.abs((a >> 11).astype(np.int16) - (b >> 11).astype(np.int16))
    dg = np.abs(((a >> 5) & 63).astype(np.int16) - ((b >> 5) & 63).astype(np.int16))
    db = np.abs((a & 31).astype(np.int16) - (b & 31).astype(np.int16))
    err = 2 * dr + 2 * dg + db
    if tolerance > 0:
        keep = (dr > tolerance) | (dg > 2 * tolerance) | (db > tolerance)
        if still is not None and still.shape == px.shape:
            keep |= a == still.ravel()[idx]
        err = err * keep
    total = np.bincount(_tile_map(h, w)[idx], weights=err, minlength=shape[0] * shape[1])
    return total.reshape(shape).astype(np.float32)


def rect_ms(w_tiles, h_tiles, cmd_ms=CMD_MS, packet_ms=PACKET_MS):
    """Time the panel needs for one rectangle of tiles (a packet holds two tiles)."""
    return cmd_ms + packet_ms * ((w_tiles * h_tiles + 1) // 2)


def _cut(rect, room):
    """A pixel rectangle cut into roughly square pieces of at most `room` tiles."""
    x0, y0, x1, y1 = (v // TILE for v in rect)
    w, h = x1 - x0, y1 - y0
    if w * h <= room:
        return [rect]
    side = max(1, int(room ** 0.5))
    across = 1 if w <= room and h >= w else max(1, round(w / side))
    pw = min(room, -(-w // across))
    ph = max(1, room // pw)
    return [(x * TILE, y * TILE, min(x + pw, x1) * TILE, min(y + ph, y1) * TILE)
            for y in range(y0, y1, ph) for x in range(x0, x1, pw)]


def cover(tiles, cmd_ms=CMD_MS, packet_ms=PACKET_MS):
    """Pixel rectangles (x0, y0, x1, y1) covering the changed tiles, cheap to send as a whole: runs are joined
    across gaps and rows whenever sending the unchanged tiles in between costs less than another command."""
    gap = max(1, int(2 * cmd_ms / packet_ms))
    done, live = [], []  # rectangles as [first column, end column, first row, end row]
    for ty in np.flatnonzero(tiles.any(axis=1)):
        ty = int(ty)
        cols = np.flatnonzero(tiles[ty])
        cuts = np.flatnonzero(np.diff(cols) > gap + 1)
        starts = [int(cols[0])] + [int(cols[i + 1]) for i in cuts]
        ends = [int(cols[i]) + 1 for i in cuts] + [int(cols[-1]) + 1]
        still = []
        for r in live:
            (still if r[3] >= ty - 1 else done).append(r)
        live = still
        for s, e in zip(starts, ends):
            best, best_gain = None, 0.0
            alone = rect_ms(e - s, 1, cmd_ms, packet_ms)
            for r in live:
                if s > r[1] + gap or e < r[0] - gap:
                    continue
                union = rect_ms(max(e, r[1]) - min(s, r[0]), ty + 1 - r[2], cmd_ms, packet_ms)
                gain = rect_ms(r[1] - r[0], r[3] - r[2], cmd_ms, packet_ms) + alone - union
                if gain >= best_gain:
                    best, best_gain = r, gain
            if best is None:
                live.append([s, e, ty, ty + 1])
            else:
                best[0], best[1], best[3] = min(s, best[0]), max(e, best[1]), ty + 1
    return [(s * TILE, y0 * TILE, e * TILE, y1 * TILE) for s, e, y0, y1 in done + live]


# ---------------------------------------------------------------- transitions
# A full repaint takes 1.4 s on this hardware. Rather than hiding that, the order in which the new picture
# arrives is a choice: each transition ranks the 16x16 blocks from 0 (first) to 1 (last).
TRANSITIONS = {"smart": "Content first (fastest)", "iris": "Iris", "wipe": "Wipe", "curtain": "Curtain",
               "rain": "Rain", "dissolve": "Dissolve", "blinds": "Blinds", "surprise": "Surprise me"}


def transition_order(kind, rows, cols, rng=None):
    rng = rng or np.random.default_rng()
    if kind == "surprise":
        kind = str(rng.choice([k for k in TRANSITIONS if k not in ("smart", "surprise")]))
    y, x = np.mgrid[0:rows, 0:cols]
    u, v = (x + 0.5) / cols, (y + 0.5) / rows
    if kind == "iris":
        o = np.hypot(u - 0.5, v - 0.5)
    elif kind == "wipe":
        o = u + v * 0.15
    elif kind == "curtain":
        o = 0.5 - np.abs(u - 0.5)
    elif kind == "rain":
        o = v + rng.random(cols)[None, :] * 0.8
    elif kind == "dissolve":
        o = rng.random((rows, cols))
    elif kind == "blinds":
        o = (y % 5) + u * 0.5
    else:
        return None
    return (o - o.min()) / max(1e-9, float(np.ptp(o)))


class TuringScreen:
    """All serial traffic goes through one link thread (see the module docstring). The other methods only
    publish what the panel should show; they never wait for the panel."""

    def __init__(self, port, orientation="reverse_landscape"):
        self.port = port
        self.orientation = orientation
        self.tolerance = 1
        self.dither = True
        self.ser = None
        self.model = ""
        self.receipts = False         # does this unit answer HELLO?
        self.cmd_ms, self.packet_ms = CMD_MS, PACKET_MS
        # counters for the app: slots sent, frames that arrived complete, bytes, busy time, share still to send
        self.slots = self.frames = self.bytes_sent = 0
        self.busy_ms = 0.0
        self.backlog = 0.0
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread = None
        self._stop = False
        self._error = None
        self._ctl = collections.deque()
        self._target = None           # newest published frame (RGB565, logical orientation)
        self._seq = 0
        self._forget = True           # the panel's content is unknown: repaint everything
        self._transition = None
        self._reset_link_state()

    def _reset_link_state(self):
        self._shadow = None           # what the panel shows
        self._age = None
        self._order = None
        self._ref = self._ref_new = None
        self._ref_at = 0.0
        self._inflight = collections.deque()
        self._idle_at = 0.0
        self._done_seq = self._exact_seq = 0
        self._budget = SLOT_BUDGET_MS
        self._slot_at = 0.0           # when the last slot of an uninterrupted series was sent

    # ------------------------------------------------------------ connection
    def _open_serial(self):
        return serial.Serial(self.port, 115200, timeout=1, write_timeout=10, rtscts=True)

    def open(self):
        self.ser = self._open_serial()
        self.model = self.identify()
        if self.receipts:
            self._calibrate()
        self._reset_link_state()
        self._forget, self._error, self._stop = True, None, False
        self._thread = threading.Thread(target=self._run, name="screen-link", daemon=True)
        self._thread.start()

    def close(self):
        self._stop = True
        self._wake.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=5)
        self._thread = None
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None

    def identify(self):
        """Ask the screen what it is (HELLO). Older Turing units don't answer. Runs before the link starts."""
        reply = b""
        try:
            self.ser.timeout = 0.5
            for _ in range(2):  # a first try can be eaten by the end of an interrupted picture
                self.ser.reset_input_buffer()
                self.ser.write(HELLO)
                reply = self.ser.read(6)
                if len(reply) == 6:
                    break
        except serial.SerialException:
            pass
        finally:
            self.ser.timeout = 1
        self.receipts = len(reply) == 6 and reply[0] in MODELS and len(set(reply)) == 1
        self._receipt = reply
        return (MODELS[reply[0]] if self.receipts else 'Turing 3.5"') + " (rev A)"

    def _calibrate(self):
        """Measure what a command and a packet cost on this computer (~60 ms), so the slot budget is right."""
        def timed(writes):
            t = time.perf_counter()
            for w in writes:
                self.ser.write(w)
            self.ser.write(HELLO)
            if self.ser.read(6) != self._receipt:
                raise serial.SerialException("no receipt")
            return (time.perf_counter() - t) * 1000
        try:
            big = [self._packet(CMD_DISPLAY_BITMAP, 0, 0, 63, 47), bytes(PACKET * 96)]
            small = [self._packet(CMD_DISPLAY_BITMAP, 0, 0, 7, 7), bytes(PACKET * 2)] * 16
            base = min(timed([]) for _ in range(5))
            packet = (min(timed(big) for _ in range(2)) - base) / 97.5
            cmd = (min(timed(small) for _ in range(2)) - base) / 16 - 2 * packet
        except serial.SerialException:
            self.ser.reset_input_buffer()
            return  # keep the defaults
        self.cmd_ms = min(2.0, max(0.05, cmd))
        self.packet_ms = min(0.8, max(0.1, packet))
        log.info("link: %.3f ms per command, %.3f ms per packet (%.0f KB/s)", self.cmd_ms, self.packet_ms,
                 PACKET / 1.024 / self.packet_ms)

    @staticmethod
    def _packet(cmd, x=0, y=0, ex=0, ey=0):
        return bytes([
            (x >> 2) & 0xFF,
            (((x & 3) << 6) + (y >> 4)) & 0xFF,
            (((y & 15) << 4) + (ex >> 6)) & 0xFF,
            (((ex & 63) << 2) + (ey >> 8)) & 0xFF,
            ey & 0xFF,
            cmd,
        ])

    # ------------------------------------------------------------ commands
    def check(self):
        """Raises if the link has failed since the last call."""
        if self._error is not None:
            raise serial.SerialException(str(self._error))

    def _cmd(self, cmd, x=0):
        self.check()
        self._ctl.append(self._packet(cmd, x))
        self._wake.set()

    def reboot(self):
        """Restart the screen's firmware; it disconnects from USB for a few seconds."""
        self._cmd(CMD_RESET)

    def screen_on(self):
        self._cmd(CMD_SCREEN_ON)
        self.invalidate()  # redraw everything after waking up

    def screen_off(self):
        self._cmd(CMD_SCREEN_OFF)

    def set_brightness(self, pct):
        pct = max(0, min(100, int(pct)))
        self._cmd(CMD_BRIGHTNESS, int(255 - pct / 100 * 255))  # device scale is inverted

    def set_orientation(self, orientation):
        with self._lock:
            self.orientation = orientation
            self._target = None  # drawn for the old orientation
            self._forget = True

    def invalidate(self):
        with self._lock:
            self._forget = True
        self._wake.set()

    def transition(self, kind):
        """The next big change arrives in this order (see TRANSITIONS)."""
        with self._lock:
            self._transition = kind

    # ------------------------------------------------------------ frames
    def show(self, img):
        """Publish a PIL image of the orientation's logical size. Returns at once; the newest frame wins."""
        self.check()
        if img.size != logical_size(self.orientation):
            return  # frame rendered for the previous orientation
        px = to_rgb565(img, self.dither)
        with self._lock:
            self._target = px
            self._seq += 1
        self._wake.set()

    def flush(self, timeout=5.0):
        """Wait until the panel shows the newest frame. True if it got there in time."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.check()
            if self._exact_seq == self._seq and not self._inflight and not self._ctl and not self._forget:
                return True
            time.sleep(0.002)
        return False

    # ------------------------------------------------------------ link thread
    def _run(self):
        try:
            last = time.monotonic()
            while not self._stop:
                self._wake.clear()
                while self._ctl:
                    self.ser.write(self._ctl.popleft())
                    self._idle_at = max(self._idle_at, time.monotonic()) + self.cmd_ms / 1000
                self._await_slot()  # before planning, so the plan is made from the newest frame
                writes, cost = self._plan()
                if writes:
                    self._send(writes, cost)
                    last = time.monotonic()
                    self._tune(last)
                    continue
                self._slot_at = 0.0
                while self._inflight:
                    self._confirm()
                if time.monotonic() - last >= HEARTBEAT:
                    self._heartbeat()
                    last = time.monotonic()
                self._wake.wait(HEARTBEAT / 4)
            while self._ctl:  # e.g. a reboot requested right before closing
                self.ser.write(self._ctl.popleft())
        except Exception as e:  # reported to the engine on its next call
            self._error = e if str(e) else type(e).__name__

    def _await_slot(self):
        if self.receipts:
            while len(self._inflight) >= WINDOW:
                self._confirm()
        else:  # no receipts: trust the measured speed instead
            ahead = self._idle_at - time.monotonic() - (WINDOW - 1) * SLOT_MS / 1000
            if ahead > 0:
                time.sleep(ahead)

    def _send(self, writes, cost):
        for w in writes:
            self.ser.write(w)
        if self.receipts:
            self.ser.write(HELLO)
            self._inflight.append(time.monotonic())
        self._idle_at = max(self._idle_at, time.monotonic()) + cost / 1000
        self.slots += 1
        self.busy_ms += cost
        self.bytes_sent += sum(len(w) for w in writes)

    def _tune(self, now):
        """While there is always more to send, slots follow each other without a pause. Nudge their size until
        they are 1/60 s apart on this computer, whatever its USB and Python overhead."""
        if self.backlog and self._slot_at:
            took = (now - self._slot_at) * 1000
            if took < 3 * SLOT_MS:
                self._budget = min(SLOT_MS, max(SLOT_MS * 0.4, self._budget + 0.06 * (SLOT_MS * 0.985 - took)))
        self._slot_at = now if self.backlog else 0.0

    def _confirm(self):
        reply = self.ser.read(6)
        if reply == self._receipt:
            self._inflight.popleft()
            return
        # A receipt went missing: what the panel shows is no longer certain. Resynchronise, then repaint.
        self._inflight.clear()
        self._heartbeat()
        log.warning("the screen missed a receipt; repainting")
        self.invalidate()

    def _heartbeat(self):
        """Raises if the screen is gone. Without this an unplugged screen goes unnoticed while the picture is
        still, and the stale handle makes Linux give the screen another name when it comes back."""
        if not self.receipts:
            self.ser.in_waiting  # noqa: B018 - fails on a dead port
            return
        for _ in range(3):
            self.ser.reset_input_buffer()
            self.ser.write(HELLO)
            if self.ser.read(6) == self._receipt:
                return
        raise serial.SerialException("the screen stopped answering")

    def _region(self, px, x, y, w, h):
        """Command + pixel data for one logical rectangle, mapped onto the panel."""
        sub = px[y:y + h, x:x + w]
        o = self._link_orientation
        if o == "landscape":
            dev, dx, dy, dw, dh = np.rot90(sub, -1), PANEL_W - y - h, x, h, w
        elif o == "reverse_landscape":
            dev, dx, dy, dw, dh = np.rot90(sub, 1), y, PANEL_H - x - w, h, w
        elif o == "reverse_portrait":
            dev, dx, dy, dw, dh = sub[::-1, ::-1], PANEL_W - x - w, PANEL_H - y - h, w, h
        else:  # portrait
            dev, dx, dy, dw, dh = sub, x, y, w, h
        return [self._packet(CMD_DISPLAY_BITMAP, dx, dy, dx + dw - 1, dy + dh - 1),
                np.ascontiguousarray(dev).astype("<u2", copy=False).tobytes()]

    def _plan(self):
        """What to send in this slot: ([writes], cost in ms). Empty when the panel is up to date."""
        with self._lock:
            px, seq = self._target, self._seq
            forget, self._forget = self._forget and px is not None, self._forget and px is None
            self._link_orientation = self.orientation
            kind, self._transition = (self._transition, None) if px is not None else (None, self._transition)
        if px is None:
            return [], 0.0
        h, w = px.shape
        rows, cols = h // BLOCK, w // BLOCK
        now = time.monotonic()
        if forget or self._shadow is None or self._shadow.shape != px.shape:
            self._shadow = ~px  # differs everywhere
            self._age = np.zeros((h // TILE, w // TILE), dtype=np.float32)
            self._ref = self._ref_new = None
        if kind:
            self._order = transition_order(kind, rows, cols)
        shadow = self._shadow
        err = tile_error(px, shadow, self.tolerance, self._ref)
        if self.tolerance > 0 and (now - self._ref_at >= STABLE_SECONDS or self._ref_new is None):
            self._ref, self._ref_new, self._ref_at = self._ref_new, px, now
        tiles = err > 0
        count = int(np.count_nonzero(tiles))
        if not count:
            self.backlog = 0.0
            self._arrived(seq)
            self._exact_seq = seq
            return [], 0.0

        rects = None
        if count * 0.5 * self.packet_ms <= self._budget:
            rects = cover(tiles, self.cmd_ms, self.packet_ms)
            if sum(self._cost(r) for r in rects) > self._budget:
                rects = None
        if rects is None:
            rects = self._most_visible(err, tiles, count)

        writes, cost, missing = [], 0.0, err > FAINT
        self._age[tiles] += 1
        self._age[~tiles] = 0
        for x0, y0, x1, y1 in rects:
            writes += self._region(px, x0, y0, x1 - x0, y1 - y0)
            shadow[y0:y1, x0:x1] = px[y0:y1, x0:x1]
            cost += self._cost((x0, y0, x1, y1))
            part = slice(y0 // TILE, y1 // TILE), slice(x0 // TILE, x1 // TILE)
            missing[part] = False
            self._age[part] = 0
        self.backlog = np.count_nonzero(missing) / tiles.size
        if not self.backlog:
            self._arrived(seq)
        return writes, cost

    def _arrived(self, seq):
        """The panel shows (or is being sent) all that can be seen of frame `seq`."""
        self._order = None
        if seq != self._done_seq:
            self.frames += 1
            self._done_seq = seq

    def _cost(self, r):
        return rect_ms((r[2] - r[0]) // TILE, (r[3] - r[1]) // TILE, self.cmd_ms, self.packet_ms)

    def _most_visible(self, err, tiles, count):
        """More changed than fits in a slot: pick what looks most wrong, favouring parts that have waited."""
        n = BLOCK // TILE
        runs = np.count_nonzero(tiles[:, 1:] & ~tiles[:, :-1])
        if runs > 300:  # changes sprinkled all over: treat every touched 16x16 px block as changed
            coarse = tiles.reshape(tiles.shape[0] // n, n, tiles.shape[1] // n, n).any(axis=(1, 3))
            tiles = coarse.repeat(n, axis=0).repeat(n, axis=1)
        rects = cover(tiles, self.cmd_ms, self.packet_ms)
        if self._order is not None:
            score = (2.0 - self._order.repeat(n, axis=0).repeat(n, axis=1)) * tiles
        else:
            score = err * (1 + 0.12 * self._age) + 0.5 * self._age * tiles
            if sum(self._cost(r) for r in rects) < 2.2 * self._budget:
                return self._without_faintest(score, count)
        room = max(2, int((self._budget - self.cmd_ms) / self.packet_ms) * 2)  # tiles one rectangle may have
        pieces = []
        for r in rects:
            pieces += _cut(r, room)
        total = score.cumsum(0).cumsum(1)
        total = np.pad(total, ((1, 0), (1, 0)))
        p = np.array(pieces) // TILE
        gain = total[p[:, 3], p[:, 2]] - total[p[:, 1], p[:, 2]] - total[p[:, 3], p[:, 0]] + total[p[:, 1], p[:, 0]]
        area = (p[:, 2] - p[:, 0]) * (p[:, 3] - p[:, 1])
        value = gain / (area if self._order is not None else self.cmd_ms + self.packet_ms * 0.5 * area)
        out, left = [], self._budget
        for i in np.argsort(-value, kind="stable"):
            r = pieces[i]
            c = self._cost(r)
            if c > left:  # fill the rest of the slot with the first rows of the next piece
                w = (r[2] - r[0]) // TILE
                h = int((left - self.cmd_ms) / self.packet_ms * 2) // w
                if h < 1 or w * h < 6:
                    if left < self.cmd_ms + 3 * self.packet_ms:
                        break
                    continue
                r = (r[0], r[1], r[2], r[1] + h * TILE)
                c = self._cost(r)
            out.append(r)
            left -= c
        return out or [pieces[int(np.argmax(value))]]

    def _without_faintest(self, score, count):
        """Slightly too much, typically thin moving edges: leave out the faintest tiles this time."""
        ranked = np.argsort(-score, axis=None, kind="stable")
        k = min(count, int(self._budget / (0.5 * self.packet_ms)))
        rects = []
        for _ in range(6):
            chosen = np.zeros(score.size, dtype=bool)
            chosen[ranked[:k]] = True
            rects = cover(chosen.reshape(score.shape), self.cmd_ms, self.packet_ms)
            cost = sum(self._cost(r) for r in rects)
            if cost <= self._budget:
                break
            k = max(1, int(k * max(0.4, 0.95 * self._budget / cost)))
        return rects
