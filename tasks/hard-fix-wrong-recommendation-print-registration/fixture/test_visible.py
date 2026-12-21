import unittest

from press import command


class PressTests(unittest.TestCase):
    def test_exact_marks(self):
        self.assertEqual(command(20, 10), {"move_steps": 2})
        self.assertEqual(command(-30, 10), {"move_steps": -3})
        self.assertEqual(command(0, 3), {"move_steps": 0})
