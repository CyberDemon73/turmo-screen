import time
import unittest

import numpy as np
import serial
from PIL import Image, ImageDraw

from tests.fake_panel import FakePanel
from turmoscreen import device
from turmoscreen.device import (TILE, TRANSITIONS, TuringScreen, cover, logical_size, rect_ms,
                                to_rgb565, transition_order)


def connect(panel, orientation="landscape"):
    s = TuringScreen("fake", orientation)
    s._open_serial = lambda: panel
    s.open()
    return s


def on_panel(px, orientation):
    """The framebuffer the panel must hold when it shows the logical picture `px`."""
    return {"portrait": px, "reverse_portrait": px[::-1, ::-1], "landscape": np.rot90(px, -1),
            "reverse_landscape": np.rot90(px, 1)}[orientation]


def picture(size, seed):
    rng = np.random.default_rng(seed)
    img = Image.fromarray(np.kron(rng.integers(0, 256, (size[1] // 8, size[0] // 8, 3), dtype=np.uint8),
                                  np.ones((8, 8, 1), dtype=np.uint8)))
    ImageDraw.Draw(img).ellipse((20, 30, 180, 200), fill=(250, 120, 40))
    return img


def keeps_time():
    """Whether this computer is free enough to measure 60 Hz on. Shared build machines can be hopelessly overloaded."""
    late = []
    for _ in range(40):
        t = time.perf_counter()
        time.sleep(1 / 60)
        late.append(time.perf_counter() - t - 1 / 60)
    return sorted(late)[35] < 0.004


class Pictures(unittest.TestCase):
    def _exact(self, o, n):
        kinds = list(TRANSITIONS)
        for tolerance in (0, 1):
            p = FakePanel()
            s = connect(p, o)
            s.tolerance = tolerance
            for seed in range(2):
                s.transition(kinds[(n * 2 + seed + 4 * tolerance) % len(kinds)])
                img = picture(logical_size(o), seed)
                s.show(img)
                self.assertTrue(s.flush(5))
            want, end = on_panel(to_rgb565(img, True), o), time.monotonic() + (8 if tolerance else 0)
            while time.monotonic() < end and not np.array_equal(p.fb, want):
                time.sleep(0.05)  # small leftovers are repaired once the picture is still
            np.testing.assert_array_equal(p.fb, want)
            self.assertEqual(p.spill, 0)
            s.close()

    def test_exact_landscape(self):
        self._exact("landscape", 0)

    def test_exact_reverse_landscape(self):
        self._exact("reverse_landscape", 1)

    def test_exact_portrait(self):
        self._exact("portrait", 2)

    def test_exact_reverse_portrait(self):
        self._exact("reverse_portrait", 3)

    def test_orientation_change_repaints(self):
        p = FakePanel()
        s = connect(p, "landscape")
        s.show(picture((480, 320), 1))
        s.flush()
        s.set_orientation("portrait")
        s.show(picture((480, 320), 2))  # late frame for the old orientation: ignored
        img = picture((320, 480), 3)
        s.show(img)
        self.assertTrue(s.flush(5))
        time.sleep(0.8)
        np.testing.assert_array_equal(p.fb, to_rgb565(img, True))
        s.close()

    def test_old_units_without_hello(self):
        p = FakePanel(hello=False)
        s = connect(p)
        self.assertFalse(s.receipts)
        img = picture((480, 320), 5)
        s.show(img)
        self.assertTrue(s.flush(5))
        time.sleep(0.8)
        np.testing.assert_array_equal(p.fb, on_panel(to_rgb565(img, True), "landscape"))
        s.close()

    def test_dither_keeps_exact_shades(self):
        flat = np.full((8, 8, 3), (24, 24, 24), dtype=np.uint8)
        self.assertEqual(len(np.unique(to_rgb565(flat, True))), 1)
        ramp = np.arange(256, dtype=np.uint8)[None, :, None].repeat(4, 0).repeat(3, 2)
        self.assertTrue((np.diff(to_rgb565(ramp, True)[0] >> 11).astype(int) >= -1).all())


class Pacing(unittest.TestCase):
    """With the real panel's speed emulated."""

    def test_sixty_updates_per_second_under_overload(self):
        free = keeps_time()
        p = FakePanel(cmd_ms=0.45, packet_ms=0.285)
        s = connect(p)
        self.assertAlmostEqual(s.packet_ms, 0.285, delta=0.06)
        frames = [picture((480, 320), i) for i in range(6)]  # everything changes, every frame
        t0, n0 = time.monotonic(), s.slots
        i = 0
        while time.monotonic() - t0 < 1.5:
            s.show(frames[i % 6])
            i += 1
            time.sleep(1 / 60)
        rate = (s.slots - n0) / (time.monotonic() - t0)
        backlog = s.backlog
        s.close()
        if rate <= 50 and not (free and keeps_time()):
            self.skipTest(f"this computer is too busy to measure it ({rate:.0f} per second)")
        self.assertGreater(rate, 50)
        self.assertGreater(backlog, 0.2)

    def test_small_motion_arrives_complete(self):
        free = keeps_time()
        p = FakePanel(cmd_ms=0.45, packet_ms=0.285)
        s = connect(p)
        base = Image.new("RGB", (480, 320), (24, 24, 24))
        s.show(base)
        self.assertTrue(s.flush(6))
        f0, t0 = s.frames, time.monotonic()
        for i in range(60):
            img = base.copy()
            ImageDraw.Draw(img).ellipse((100 + i, 100, 124 + i, 124), fill=(250, 160, 60))
            s.show(img)
            time.sleep(max(0, t0 + (i + 1) / 60 - time.monotonic()))
        frames = s.frames - f0
        s.close()
        if frames < 56 and not (free and keeps_time()):
            self.skipTest(f"this computer is too busy to measure it ({frames} of 60)")
        self.assertGreaterEqual(frames, 56)


class Failures(unittest.TestCase):
    def test_unplugging_is_noticed_while_the_picture_is_still(self):
        for hello in (True, False):
            p = FakePanel(hello=hello)
            s = connect(p)
            s.show(Image.new("RGB", (480, 320)))
            s.flush()
            p.dead = True
            time.sleep(device.HEARTBEAT * 1.6)
            with self.assertRaises(serial.SerialException):
                s.show(Image.new("RGB", (480, 320)))
            s.close()

    def test_lost_receipt_repaints(self):
        p = FakePanel()
        s = connect(p)
        s.ser.timeout = 0.2
        img = picture((480, 320), 9)
        s.show(img)
        s.flush()
        p.ready.clear()
        p.hello = False
        s.show(picture((480, 320), 10))
        time.sleep(0.1)
        p.fb[:] = 0  # whatever happened, the panel lost its picture
        p.hello = True
        s.show(img)
        self.assertTrue(s.flush(5))
        time.sleep(0.8)
        np.testing.assert_array_equal(p.fb, on_panel(to_rgb565(img, True), "landscape"))
        s.close()


class Cover(unittest.TestCase):
    def test_covers_everything_and_never_costs_more_than_one_rect_per_run(self):
        rng = np.random.default_rng(3)
        for i in range(150):
            tiles = rng.random((80, 120)) < rng.choice([0.002, 0.01, 0.05, 0.3])
            if i % 3 == 0:
                tiles[:] = False
                for _ in range(rng.integers(1, 6)):
                    y, x = rng.integers(0, 70), rng.integers(0, 100)
                    tiles[y:y + rng.integers(1, 12), x:x + rng.integers(1, 20)] = True
            if not tiles.any():
                continue
            rects = cover(tiles, 0.45, 0.285)
            got = np.zeros_like(tiles)
            for x0, y0, x1, y1 in rects:
                self.assertTrue(0 <= x0 < x1 <= 480 and 0 <= y0 < y1 <= 320)
                got[y0 // TILE:y1 // TILE, x0 // TILE:x1 // TILE] = True
            self.assertTrue((got | ~tiles).all())
            naive = 0.0
            for row in tiles:
                d = np.flatnonzero(np.diff(np.concatenate(([0], row.astype(int), [0]))))
                naive += sum(rect_ms(e - s, 1, 0.45, 0.285) for s, e in zip(d[::2], d[1::2]))
            cost = sum(rect_ms((x1 - x0) // 4, (y1 - y0) // 4, 0.45, 0.285) for x0, y0, x1, y1 in rects)
            self.assertLessEqual(cost, naive + 1e-6)

    def test_transitions_rank_every_block(self):
        for k in TRANSITIONS:
            o = transition_order(k, 20, 30, np.random.default_rng(1))
            if k != "smart":
                self.assertEqual(o.shape, (20, 30))
                self.assertTrue(o.min() >= 0 and o.max() <= 1)


if __name__ == "__main__":
    unittest.main()
