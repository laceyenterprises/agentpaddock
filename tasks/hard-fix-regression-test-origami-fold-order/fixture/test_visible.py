import unittest

from folding_guide import pages


class FoldingTests(unittest.TestCase):
    def test_already_ordered_single_fold(self):
        self.assertEqual(
            pages({"crease": [], "close": ["crease"]}), ["crease", "close"]
        )

    def test_no_steps(self):
        self.assertEqual(pages({}), [])
