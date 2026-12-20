import unittest
import inventory
from checkout import place_order


class TestBehavior(unittest.TestCase):
    def test_private_preview(self):
        self.assertEqual(inventory._preview({"ink": 3}, [("ink", 2)]), {"ink": 1})

    def test_rejection_preserves_cart_inventory(self):
        stock = {"ochre": 6, "brush": 4}
        approved = place_order(stock, iter([("brush", 1), ("ochre", 4), ("ochre", 3)]))
        self.assertFalse(approved)
        self.assertEqual(stock, {"ochre": 6, "brush": 4})

    def test_repeated_lines_can_fit(self):
        stock = {"ochre": 6, "brush": 4}
        self.assertTrue(place_order(stock, iter([("ochre", 2), ("ochre", 4)])))
        self.assertEqual(stock, {"ochre": 0, "brush": 4})
