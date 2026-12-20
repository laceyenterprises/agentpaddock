import unittest
from summary import daily_average


class TestBehavior(unittest.TestCase):
    def test_known_units(self):
        self.assertEqual(
            daily_average([{"unit": "F", "value": 50}, {"unit": "C", "value": 20}]), 15
        )
