import unittest
from renderer import RenderQueue


class TestBehavior(unittest.TestCase):
    def test_requests_that_fit(self):
        self.assertEqual(RenderQueue(2, 10).decisions([1, 1, 20]), [True, True, True])
