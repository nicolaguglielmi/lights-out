import unittest

from app import metrics


class MetricsTest(unittest.TestCase):
    def test_one_line_per_counter(self):
        self.assertEqual(len(metrics.metrics_text().splitlines()), 2)
