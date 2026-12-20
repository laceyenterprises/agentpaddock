import unittest
from gallery import browse


def tile(rank, identifier):
    return {"rank": rank, "id": identifier}


class TestBehavior(unittest.TestCase):
    def test_first_page(self):
        self.assertEqual(
            browse([tile(2, "b"), tile(1, "a")], limit=1), (["a"], (1, "a"))
        )
