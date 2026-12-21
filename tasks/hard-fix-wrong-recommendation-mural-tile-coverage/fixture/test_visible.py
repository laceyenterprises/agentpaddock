import unittest

from mural import dirty_tiles


class MuralTests(unittest.TestCase):
    def test_non_boundary_passes(self):
        self.assertEqual(dirty_tiles(3, 19, 10), [0, 1])
        self.assertEqual(dirty_tiles(11, 12, 10), [1])
