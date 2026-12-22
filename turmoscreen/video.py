"""Prepares animated images for a very slow screen.

The panel takes about 220 KB/s: a full 480x320 picture needs 1.4 s, so an animation only looks fluid when little
of the picture changes from frame to frame. Three steps get the most out of that:

1. stabilise  - GIF palettes and dithering make still areas flicker by a few shades. Pixels only change when they
                really change, which often halves the data.
2. in-between - most GIFs run at 10-15 fps. "Fluid" adds motion-compensated frames in between, up to 60 fps.
3. size       - the biggest size at which the changes still fit through the link, using its measured speed.
"""
import bisect

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageSequence

from .device import (BLOCK, CMD_MS, FAINT, PACKET_MS, TILE, cover, rect_ms, tile_error,
                     to_rgb565)

LINK_SHARE = 0.68   # of the link's time a clip may need: above this, frames stop arriving complete
MAX_FRAMES = 400        # source frames read from a file
MAX_TOTAL = 1600        # frames kept in memory, in-betweens included
MOTION = {"fluid": "Fluid: up to 60 fps, adds in-between frames",
          "balanced": "Balanced: every frame arrives complete",
          "big": "Big picture: motion first, detail follows"}
# How much more than the link can carry a clip may change. The driver sends the most visible parts first, so on the
# real screen 2.6 still leaves only 3-11 % of the picture behind on average.
OVERCOMMIT = {"fluid": 1.6, "balanced": 1.6, "big": 2.6}
MIN_SCALE = 0.15
READABLE_SCALE = 0.36  # of the size that fills the screen: "smart" never goes below it


class Clip:
    """Frames ready to paste onto a still background, with their timing."""

    def __init__(self, frames, durations, background, position=(0, 0), info=""):
        self.frames, self.background, self.position, self.info = frames, background, position, info
        self.ends, t = [], 0.0
        for d in durations:
            t += d
            self.ends.append(t)
        self.total = t
        self.min_duration = min(durations)
        self._last = (None, None)

    def index_at(self, ms):
        return bisect.bisect_right(self.ends, ms % self.total) % len(self.frames)

    def frame_at(self, ms):
        i = self.index_at(ms)
        if self._last[0] != i:
            img = self.background.copy()
            img.paste(Image.fromarray(self.frames[i]), self.position)
            self._last = (i, img)
        return self._last[1]


# ---------------------------------------------------------------- reading
def read_frames(path):
    """(list of RGB arrays, durations in ms); every frame complete, whatever the file's disposal tricks."""
    frames, durations = [], []
    with Image.open(path) as im:
        for i, fr in enumerate(ImageSequence.Iterator(im)):
            if i >= MAX_FRAMES:
                break
            try:
                ms = float(fr.info.get("duration") or im.info.get("duration") or 100)
            except (TypeError, ValueError):
                ms = 100.0
            durations.append(ms if ms >= 20 else 100.0)  # browsers do the same with "as fast as possible"
            rgba = fr.convert("RGBA")
            flat = Image.new("RGB", rgba.size, (0, 0, 0))
            flat.paste(rgba, mask=rgba.getchannel("A"))
            frames.append(flat)
    if not frames:
        raise ValueError("no frames found")
    return frames, durations


# ---------------------------------------------------------------- 1. stabilise
def stabilise(frames, threshold=14):
    """Hold every pixel until it changes by more than `threshold`, or until its surroundings really move."""
    if len(frames) < 2:
        return list(frames)
    out = [frames[0]]
    held = frames[0].astype(np.int16)
    for f in frames[1:]:
        cur = f.astype(np.int16)
        change = np.abs(cur - held).max(axis=2)
        moving = change > threshold
        if moving.any():
            # A pixel next to real motion takes its new value too, or moving edges would leave a halo.
            m = np.asarray(Image.fromarray(moving.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(3))) > 0
            held = np.where(m[..., None], cur, held)
        out.append(held.astype(np.uint8))
    return out


# ---------------------------------------------------------------- 2. in-between frames
def _box(a, r):
    """Mean over a (2r+1)^2 window."""
    p = np.pad(a, ((r + 1, r), (r + 1, r)), mode="edge").cumsum(0, dtype=np.float64).cumsum(1)
    n = 2 * r + 1
    return ((p[n:, n:] - p[:-n, n:] - p[n:, :-n] + p[:-n, :-n]) / (n * n)).astype(np.float32)


def _sample(img, y, x):
    """img at fractional positions (bilinear, edge repeated); img is (h, w) or (h, w, channels)."""
    h, w = img.shape[:2]
    y, x = np.clip(y, 0, h - 1.001), np.clip(x, 0, w - 1.001)
    y0, x0 = y.astype(np.int32), x.astype(np.int32)
    fy, fx = (y - y0).astype(np.float32), (x - x0).astype(np.float32)
    flat, i = img.reshape(h * w, -1), y0 * w + x0
    if img.ndim == 3:
        fy, fx = fy[..., None], fx[..., None]
    else:
        flat = flat[:, 0]
    top = flat[i] * (1 - fx) + flat[i + 1] * fx
    return top * (1 - fy) + (flat[i + w] * (1 - fx) + flat[i + w + 1] * fx) * fy


def motion_field(a, b):
    """Per-pixel motion from a to b in px, seen from the moment halfway: (dy, dx, mismatch). Dense
    Lucas-Kanade on an image pyramid, looking at both frames symmetrically."""
    weights = np.array([0.3, 0.55, 0.15], dtype=np.float32)
    pyramid = [(a.astype(np.float32) @ weights, b.astype(np.float32) @ weights)]
    while min(pyramid[-1][0].shape) >= 32 and len(pyramid) < 4:
        pyramid.append(tuple(_box(g[:g.shape[0] // 2 * 2, :g.shape[1] // 2 * 2], 1)[::2, ::2] for g in pyramid[-1]))
    dy = dx = None
    for ga, gb in reversed(pyramid):
        h, w = ga.shape
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        if dy is None:
            dy, dx = np.zeros((h, w), np.float32), np.zeros((h, w), np.float32)
        else:
            dy, dx = (2 * _sample(d, y / 2, x / 2) for d in (dy, dx))
        for _ in range(3):
            wa, wb = _sample(ga, y - dy / 2, x - dx / 2), _sample(gb, y + dy / 2, x + dx / 2)
            gy, gx = np.gradient((wa + wb) / 2)
            gt = wb - wa
            r = 4
            yy, xx, xy = _box(gy * gy, r) + 2.0, _box(gx * gx, r) + 2.0, _box(gy * gx, r)
            yt, xt = _box(gy * gt, r), _box(gx * gt, r)
            det = yy * xx - xy * xy
            dy = dy - np.clip((xx * yt - xy * xt) / det, -1.5, 1.5)
            dx = dx - np.clip((yy * xt - xy * yt) / det, -1.5, 1.5)
            dy, dx = _box(dy, 1), _box(dx, 1)
    ga, gb = pyramid[0]
    miss = _box(np.abs(_sample(ga, y - dy / 2, x - dx / 2) - _sample(gb, y + dy / 2, x + dx / 2)), 2)
    return dy, dx, miss


def between(a, b, times):
    """Frames at the given times (0..1) between a and b."""
    if not np.any(a != b):
        return [a for _ in times]
    h, w = a.shape[:2]
    dy, dx, miss = motion_field(a, b)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    fa, fb = a.astype(np.float32), b.astype(np.float32)
    lost = np.clip((miss - 14) / 16, 0, 1)[..., None]  # no believable motion: fall back to a cross-fade
    still = (np.abs(fa - fb).max(axis=2, keepdims=True) == 0) & ((np.abs(dy) + np.abs(dx)) < 0.5)[..., None]
    out = []
    for t in times:
        moved = _sample(fa, y - dy * t, x - dx * t) * (1 - t) + _sample(fb, y + dy * (1 - t), x + dx * (1 - t)) * t
        mixed = moved * (1 - lost) + (fa * (1 - t) + fb * t) * lost
        out.append(np.clip(np.rint(np.where(still, fa, mixed)), 0, 255).astype(np.uint8))
    return out


def add_between(frames, durations, factor, progress=None):
    """`factor` times as many frames, the added ones interpolated; the loop's end leads into its start."""
    if factor <= 1:
        return frames, durations
    out, times = [], []
    ts = [i / factor for i in range(1, factor)]
    for i, (f, d) in enumerate(zip(frames, durations)):
        nxt = frames[(i + 1) % len(frames)]
        # A cut (most of the picture different at once) has nothing in between.
        cut = np.mean(np.abs(f.astype(np.int16) - nxt.astype(np.int16)).max(axis=2) > 48) > 0.6
        out += [f] + ([f] * len(ts) if cut else between(f, nxt, ts))
        times += [d / factor] * factor
        if progress:
            progress((i + 1) / len(frames))
    return out, times


# ---------------------------------------------------------------- 3. size
def change_ms(a, b, cmd_ms=CMD_MS, packet_ms=PACKET_MS):
    """Time the panel needs for the visible part of the step from picture a to b (RGB565, whole tiles)."""
    tiles = tile_error(b, a, 1) > FAINT
    if not tiles.any():
        return 0.0
    n = BLOCK // TILE
    if np.count_nonzero(tiles) > 600:  # too much for one slot: the driver sends it block by block
        grid = np.pad(tiles, ((0, -tiles.shape[0] % n), (0, -tiles.shape[1] % n)))
        per_block = grid.reshape(grid.shape[0] // n, n, grid.shape[1] // n, n).sum(axis=(1, 3))
        used = per_block[per_block > 0]
        return float(used.sum() * 0.5 * packet_ms * 1.12 + len(used) * 0.45 * cmd_ms)
    return sum(rect_ms((r[2] - r[0]) // TILE, (r[3] - r[1]) // TILE, cmd_ms, packet_ms)
               for r in cover(tiles, cmd_ms, packet_ms))


def _fit_size(source, size, scale):
    """Size of a source picture on the screen: `scale` of the largest that fits, in whole 4 px tiles."""
    k = min(size[0] / source[0], size[1] / source[1]) * scale
    return tuple(max(8, min(size[i], int(source[i] * k) // 4 * 4)) for i in (0, 1))


def _resize(img, wh):
    return np.asarray(img.resize(wh, Image.LANCZOS, reducing_gap=3.0))


def _padded(a):
    h, w = a.shape[:2]
    return np.pad(a, ((0, -h % TILE), (0, -w % TILE), (0, 0)), mode="edge")


def _average_ms(frames, size, scale, factor, link):
    """Average time per frame step at this size, measured on a few short runs of the clip as it will play."""
    wh = _fit_size(frames[0].size, size, scale)
    n = len(frames)
    run = min(3 if factor == 1 else 2, n - 1)
    total = count = 0
    for start in sorted({int(n * q) for q in (0.05, 0.3, 0.55, 0.8)}):
        small = stabilise([_resize(frames[(start + i) % n], wh) for i in range(run + 1)])
        for a, b in zip(small, small[1:]):
            steps = [a] + (between(a, b, [1 / factor, 2 / factor][:factor - 1]) if factor > 1 else [b])
            px = [to_rgb565(_padded(f), True) for f in steps]
            total += sum(change_ms(p, q, *link) for p, q in zip(px, px[1:]))
            count += len(px) - 1
    return total / max(1, count)


def _largest_scale(frames, size, factor, budget, link):
    """The biggest scale that fits the budget. Costs grow with the area, so a guess from one measurement is
    already close; two corrections settle it."""
    scale = 0.4
    lo, hi = MIN_SCALE, 1.0
    for _ in range(5):
        ms = _average_ms(frames, size, scale, factor, link)
        if ms <= budget:
            lo = max(lo, scale)
        else:
            hi = min(hi, scale)
        guess = scale * (budget * 0.96 / max(ms, 0.01)) ** 0.5
        guess = min(1.0, max(MIN_SCALE, guess))
        if ms <= budget and (scale >= 1.0 or guess < scale * 1.06):
            break
        scale = guess if lo < guess < hi or guess in (1.0, MIN_SCALE) else (lo + hi) / 2
        if hi - lo < 0.04:
            break
    return lo


def plan(frames, durations, size, motion, speed=1.0, link=(CMD_MS, PACKET_MS)):
    """(scale, frame-rate factor) for a clip."""
    if len(frames) < 2:
        return 1.0, 1
    fps = 1000.0 / (sum(durations) / len(durations)) * speed
    share = LINK_SHARE

    def scale_for(factor):
        return _largest_scale(frames, size, factor, 1000 / (fps * factor) * share * OVERCOMMIT[motion], link)

    # Below a readable size, a bigger picture beats complete frames: what doesn't fit follows in the next slots,
    # most visible parts first.
    if motion != "fluid":
        return max(READABLE_SCALE, scale_for(1)), 1
    tried, best = set(), (0.0, 1)
    for target in (60, 40, 25):
        factor = max(1, min(int(round(target / fps)), MAX_TOTAL // len(frames)))
        if factor in tried:
            continue
        tried.add(factor)
        scale = scale_for(factor)
        if scale > best[0] * 1.2:  # fewer frames must buy a clearly bigger picture
            best = (scale, factor)
        if scale >= READABLE_SCALE:
            break
    if best[0] < READABLE_SCALE:
        return max(READABLE_SCALE, best[0] if best[1] == 1 else scale_for(1)), 1
    return best


# ---------------------------------------------------------------- all together
def _backdrop(first, size):
    bg = ImageOps.fit(first, size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(18))
    return ImageEnhance.Brightness(bg).enhance(0.45)


def load_clip(path, fit, size, speed=1.0, motion="fluid", link=(CMD_MS, PACKET_MS), backdrop=False, progress=None):
    """fit: smart (automatic size) | fit | original | fill. `link` is the panel's measured (command, packet) ms."""
    frames, durations = read_frames(path)
    w, h = size
    factor, scale = 1, 1.0
    if fit == "fill":
        arrays = [np.asarray(ImageOps.fit(f, size, Image.LANCZOS)) for f in frames]
    else:
        if fit == "smart":
            scale, factor = plan(frames, durations, size, motion, speed, link)
        source = frames[0].size
        wh = _fit_size(source, size, scale)
        if fit == "original" and source[0] <= w and source[1] <= h:
            wh = source
        arrays = [np.asarray(f) if f.size == wh else _resize(f, wh) for f in frames]
    first = frames[0]
    del frames
    arrays = stabilise(arrays)
    native = 1000.0 / (sum(durations) / len(durations)) * speed
    arrays, durations = add_between(arrays, durations, factor, progress)
    ah, aw = arrays[0].shape[:2]
    pos = ((w - aw) // 2 // 4 * 4, (h - ah) // 2 // 4 * 4)
    bg = _backdrop(first, size) if (backdrop or fit == "fit") else Image.new("RGB", size, (0, 0, 0))
    info = f"{aw}×{ah} px · {native * factor:.0f} fps"
    if factor > 1:
        info += f" (file: {native:.0f} fps, ×{factor} in-between)"
    return Clip(arrays, durations, bg, pos, info)
