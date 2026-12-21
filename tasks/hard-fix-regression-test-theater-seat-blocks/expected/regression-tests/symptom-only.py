import unittest

from auditorium import seat_offer


class SeatTests(unittest.TestCase):
    def test_does_not_cross_an_aisle(self):
        seats = [("A", "left", 4, True), ("A", "right", 5, True)]
        self.assertEqual(seat_offer(seats, 2), [])
