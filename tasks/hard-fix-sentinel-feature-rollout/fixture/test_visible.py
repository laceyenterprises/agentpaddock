import unittest
from application import uses_new_palette


class TestBehavior(unittest.TestCase):
    def test_known_rules(self):
        self.assertTrue(uses_new_palette([{"mode": "percentage", "percent": 30}], 29))
        self.assertFalse(uses_new_palette([{"mode": "off"}, {"mode": "on"}], 0))
