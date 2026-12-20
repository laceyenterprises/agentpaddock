import unittest
from settlement import amount_to_settle


class TestBehavior(unittest.TestCase):
    def test_exact_minor_units(self):
        self.assertEqual(amount_to_settle("GLD", [("1.25", 2), ("0.10", -1)]), 240)
