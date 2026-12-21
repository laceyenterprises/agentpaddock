import unittest

from folding_guide import pages


class FoldingTests(unittest.TestCase):
    def test_prerequisite_comes_first(self):
        self.assertEqual(
            pages({"close": ["crease"], "crease": []}), ["crease", "close"]
        )

    def test_prefers_first_ready_in_guide_order(self):
        steps = {"finish": ["unfold"], "unfold": ["crease"], "crease": [], "turn": []}
        self.assertEqual(pages(steps), ["crease", "unfold", "finish", "turn"])

    def test_refuses_cycles(self):
        with self.assertRaises(ValueError):
            pages({"prep": [], "tuck": ["open"], "open": ["tuck"]})
