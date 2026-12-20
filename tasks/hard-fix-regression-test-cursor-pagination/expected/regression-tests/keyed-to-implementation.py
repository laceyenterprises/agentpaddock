import unittest
import pagination
from gallery import browse


def tile(rank, identifier):
    return {"rank": rank, "id": identifier}


class TestBehavior(unittest.TestCase):
    def test_private_sort_key(self):
        self.assertEqual(pagination._key(tile(6, "c")), (6, "c"))

    def test_deleted_anchor_in_a_tied_rank(self):
        rows = [tile(4, "c"), tile(5, "a"), tile(4, "a")]
        self.assertEqual(browse(iter(rows), (4, "b"), 1), (["c"], (4, "c")))

    def test_present_anchor_is_excluded(self):
        rows = [tile(4, "a"), tile(4, "b"), tile(5, "c")]
        self.assertEqual(browse(rows, (4, "b"), 2), (["c"], None))

    def test_deleted_anchor_past_end(self):
        self.assertEqual(browse([tile(4, "z")], (5, "a"), 2), ([], None))
