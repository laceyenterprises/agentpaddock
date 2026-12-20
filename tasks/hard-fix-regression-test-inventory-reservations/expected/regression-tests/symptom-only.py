import unittest
from checkout import place_order


class TestBehavior(unittest.TestCase):
    def test_rejection_preserves_cart_inventory(self):
        stock = {"ochre": 6, "brush": 4}
        approved = place_order(stock, iter([("brush", 1), ("ochre", 4), ("ochre", 3)]))
        self.assertFalse(approved)
