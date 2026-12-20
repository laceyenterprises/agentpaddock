import unittest
from checkout import place_order


class TestBehavior(unittest.TestCase):
    def test_distinct_items(self):
        stock = {"canvas": 5, "brush": 2}
        self.assertTrue(place_order(stock, [("canvas", 3), ("brush", 1)]))
        self.assertEqual(stock, {"canvas": 2, "brush": 1})
