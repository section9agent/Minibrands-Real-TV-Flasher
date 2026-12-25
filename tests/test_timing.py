"""Run with python -m unittest discover -s tests from the repository root."""
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

from core import media, tapefmt as tf


class TimingTests(unittest.TestCase):
    def test_header_and_sampling_rate(self):
        periods_ms = {10: 100, 9: 110, 8: 120, 7: 140, 6: 160,
                      5: 200, 4: 250, 3: 330, 2: 500}
        self.assertEqual(tuple(periods_ms), tf.FPS_CHOICES)
        for fps, ms in periods_ms.items():
            with self.subTest(fps=fps):
                rate = Fraction(1000, ms)
                self.assertEqual(tf.playback_fps(fps), rate)
                self.assertEqual(media._vf("fit", fps).split(",")[0].split(":")[0], f"fps={rate}")
                self.assertEqual(tf.frame_count(ms / 10, fps), 100)
                self.assertEqual(tf.auto_fps(tf.frame_limit(fps) / rate), fps)
                decoded = tf.Decoded("test", 1, fps, b"", frames=[b""] * 100)
                self.assertAlmostEqual(decoded.duration, ms / 10)

    def test_auto_limits_and_repeats(self):
        self.assertEqual(tf.auto_fps(71.68), 7)
        self.assertEqual(tf.auto_fps(71.69), 6)
        self.assertEqual(tf.auto_fps(81.92), 6)
        self.assertEqual(tf.auto_fps(81.93), 5)
        self.assertEqual(tf.plan_repeat(8, "max", 6), (10, 6, 50))
        self.assertEqual(tf.plan_repeat(8, "max", 2), (29, 2, 16))
        # 51.2 s fits at 10 fps, but three rounded passes of 171 frames do not.
        self.assertEqual(tf.plan_repeat(51.2 / 3, 3, "auto"), (3, 9, 155))
        self.assertEqual(tf.plan_repeat(232, 1, "auto"), (1, 2, 464))
        self.assertEqual(tf.frame_limit(2), 464)

    def test_ffmpeg_uses_the_tv_interval(self):
        try:
            media.ffmpeg_path()
        except media.MediaError as exc:
            self.skipTest(str(exc))
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "test.mkv")
            media._run(["-f", "lavfi", "-i", "testsrc2=size=160x128:rate=30:duration=7",
                        "-c:v", "ffv1", path])
            for fps, duration, count in ((6, 4, 25), (7, 7, 50), (2, 7, 14)):
                frames = media.extract_frames(path, 0, duration, "fit", fps=fps)
                self.assertEqual(len(frames), count)

    def test_audio_profiles(self):
        self.assertEqual(tf.audio_kbps(116), 48)
        self.assertEqual(tf.audio_kbps(116.5), 24)
        for kbps, size in [(48, 216), (24, 108)]:
            frame = tf.MP3_HEADERS[kbps] + bytes(size - 4)
            data = tf.ID3_TAG + frame * 100
            self.assertEqual(tf.mp3_kbps(data), kbps)
            self.assertEqual(tf.mp3_frames(data), 100)
            self.assertAlmostEqual(tf.Decoded("test", 1, 2, data).duration, 3.6)

    def test_audio_boundaries_with_ffmpeg(self):
        try:
            media.ffmpeg_path()
        except media.MediaError as exc:
            self.skipTest(str(exc))
        for repeats, kbps in [(1, 48), (2, 24)]:
            data = media.encode_mp3("", 0, 116, False, False, repeat=repeats)
            self.assertEqual(tf.mp3_kbps(data), kbps)
            self.assertGreaterEqual(tf.mp3_frames(data) * 0.036, 116 * repeats)
            self.assertLessEqual(tf.clusters(len(data)) * tf.SECTOR, tf.BAD_LO - tf.MP3_ADDR)
