import unittest
from gallery import browse


def tile(rank, identifier):
    return {"rank": rank, "id": identifier}


class TestBehavior(unittest.TestCase):
    def test_removed_tile(self):
        self.assertEqual(
            browse([tile(4, "a"), tile(6, "c")], (5, "b"), 1), (["c"], None)
        )
