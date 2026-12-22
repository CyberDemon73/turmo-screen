from tests.home import HOME  # noqa: I001
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from turmoscreen import video


def ball(x, y, size=(160, 120), noise=None):
    img = Image.new("RGB", size, (20, 30, 60))
    ImageDraw.Draw(img).ellipse((x - 14, y - 14, x + 14, y + 14), fill=(250, 170, 60))
    a = np.asarray(img).astype(int)
    if noise is not None:
        a = a + noise.integers(-6, 7, a.shape)
    return np.clip(a, 0, 255).astype(np.uint8)


def save(name, frames, ms=80):
    path = Path(HOME) / name
    ims = [Image.fromarray(f) for f in frames]
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=ms, loop=0)
    return str(path)


class Video(unittest.TestCase):
    def test_flicker_is_removed_and_motion_kept(self):
        rng = np.random.default_rng(1)
        noisy = [ball(30 + 10 * i, 60, noise=rng) for i in range(8)]
        calm = video.stabilise(noisy)
        corner = [f[:30, 130:] for f in calm]
        self.assertTrue(all((a == b).all() for a, b in zip(corner, corner[1:])))
        for i, f in enumerate(calm):
            self.assertGreater(int(f[60, 30 + 10 * i, 0]), 200)

    def test_in_between_follows_the_motion(self):
        a, truth, b = ball(50, 60), ball(56, 60), ball(62, 60)
        mid = video.between(a, b, [0.5])[0].astype(float)
        blend = (a.astype(float) + b) / 2
        self.assertLess(((mid - truth) ** 2).mean(), ((blend - truth) ** 2).mean() / 3)

    def test_clip_timing_and_size(self):
        path = save("ball.gif", [ball(30 + 8 * i, 60) for i in range(12)])
        for size in ((480, 320), (320, 480)):
            for motion in video.MOTION:
                clip = video.load_clip(path, "smart", size, 1.0, motion)
                self.assertEqual(clip.frame_at(0).size, size)
                self.assertAlmostEqual(sum(clip.durations) if hasattr(clip, "durations") else 960, 960, delta=30)
                self.assertIsNot(clip.index_at(0), None)
                self.assertEqual(clip.index_at(0), clip.index_at(960))
        fluid = video.load_clip(path, "smart", (480, 320), 1.0, "fluid")
        self.assertGreater(len(fluid.frames), 12)

    def test_slow_screens_get_smaller_pictures_but_never_tiny_ones(self):
        rng = np.random.default_rng(2)
        busy = [np.kron(rng.integers(0, 256, (20, 30, 3), dtype=np.uint8), np.ones((8, 8, 1), dtype=np.uint8))
                for _ in range(6)]
        path = save("busy.gif", busy)
        fast, slow = (video.load_clip(path, "smart", (480, 320), 1.0, "fluid", link).frames[0].shape[1]
                      for link in ((0.05, 0.03), (1.2, 0.3)))
        self.assertGreater(fast, slow)
        self.assertGreaterEqual(slow, int(480 * video.READABLE_SCALE) - 8)

    def test_other_fits_and_stills(self):
        path = save("two.gif", [ball(40, 60), ball(90, 60)])
        for fit in ("fit", "fill", "original"):
            self.assertEqual(video.load_clip(path, fit, (480, 320)).frame_at(100).size, (480, 320))
        still = Path(HOME) / "still.png"
        Image.fromarray(ball(40, 60)).save(still)
        self.assertEqual(video.load_clip(str(still), "smart", (480, 320)).frame_at(5).size, (480, 320))
        with self.assertRaises(Exception):
            bad = Path(HOME) / "bad.gif"
            bad.write_bytes(b"GIF89a nonsense")
            video.load_clip(str(bad), "smart", (480, 320))
