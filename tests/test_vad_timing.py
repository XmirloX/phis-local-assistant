import unittest

from vad_timing import release_threshold, silence_frame_limit, trailing_frames_to_keep


class VadTimingTests(unittest.TestCase):
    def test_release_hysteresis_is_below_start_threshold(self):
        self.assertAlmostEqual(release_threshold(0.50), 0.35)
        self.assertAlmostEqual(release_threshold(0.20), 0.10)
        self.assertGreaterEqual(release_threshold(0.10), 0.0)

    def test_silence_limit_rounds_up(self):
        self.assertEqual(silence_frame_limit(0.40, 16000, 512), 13)

    def test_trailing_silence_keeps_tail_without_adding_samples(self):
        self.assertEqual(trailing_frames_to_keep(13, 16000, 512), 4)
        self.assertEqual(trailing_frames_to_keep(2, 16000, 512), 2)
        self.assertEqual(trailing_frames_to_keep(0, 16000, 512), 0)


if __name__ == "__main__":
    unittest.main()
