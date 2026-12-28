import unittest

from analyze_metrics import percentile


class PercentileTests(unittest.TestCase):
    def test_interpolates_and_handles_single_sample(self):
        self.assertAlmostEqual(percentile([1.0, 2.0, 3.0, 4.0, 5.0], 95), 4.8)
        self.assertEqual(percentile([2.0], 95), 2.0)

    def test_rejects_empty_or_invalid_percentile(self):
        for values, p in (([], 95), ([1.0], -1), ([1.0], 101)):
            with self.assertRaises(ValueError):
                percentile(values, p)


if __name__ == "__main__":
    unittest.main()
