import unittest

from glaze_catalog import match


class CatalogTests(unittest.TestCase):
    def test_distinct_scores(self):
        rows = [
            {"code": "A1", "score": 1, "source": "archive"},
            {"code": "C5", "score": 4, "source": "trial"},
        ]
        self.assertEqual(match(iter(rows)), "C5")

    def test_empty_search(self):
        self.assertIsNone(match([]))
