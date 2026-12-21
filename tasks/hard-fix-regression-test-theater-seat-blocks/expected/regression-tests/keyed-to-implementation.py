import unittest
import seat_blocks

from auditorium import seat_offer


class SeatTests(unittest.TestCase):
    def test_does_not_cross_an_aisle(self):
        seats = [("A", "left", 4, True), ("A", "right", 5, True)]
        self.assertEqual(seat_offer(seats, 2), [])

    def test_keeps_rows_separate(self):
        seats = [("B", "main", 4, True), ("C", "main", 5, True)]
        self.assertEqual(seat_offer(seats, 2), [])

    def test_gap_then_valid_pair(self):
        seats = [("B", "main", n, True) for n in [1, 3, 4]]
        self.assertEqual(seat_offer(iter(seats), 2), [("B", 3), ("B", 4)])

    def test_preserves_chart_order_and_skips_reserved(self):
        seats = [("Z", "main", n, n != 1) for n in [1, 2, 3]]
        seats += [("A", "main", n, True) for n in [1, 2]]
        self.assertEqual(seat_offer(seats, 2), [("Z", 2), ("Z", 3)])

    def test_private_offset(self):
        self.assertEqual(
            seat_blocks._offset(("B", "main", 8, True), 3), ("B", "main", 5)
        )
