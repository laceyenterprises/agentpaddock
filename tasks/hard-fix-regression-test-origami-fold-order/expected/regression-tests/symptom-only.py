import unittest

from folding_guide import pages


class FoldingTests(unittest.TestCase):
    def test_prerequisite_comes_first(self):
        self.assertEqual(
            pages({"close": ["crease"], "crease": []}), ["crease", "close"]
        )
