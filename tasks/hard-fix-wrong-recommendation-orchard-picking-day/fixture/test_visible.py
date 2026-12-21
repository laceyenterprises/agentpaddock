import unittest

from datetime import datetime, timezone

from harvest_log import label


class HarvestTests(unittest.TestCase):
    def test_midday_pickings(self):
        stamp = datetime(2026, 6, 12, 12, tzinfo=timezone.utc)
        self.assertEqual(label(stamp, -240), "2026-06-12")
        self.assertEqual(label(stamp, 0), "2026-06-12")
