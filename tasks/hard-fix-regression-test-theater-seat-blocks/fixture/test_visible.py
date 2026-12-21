import unittest

from auditorium import seat_offer


class AuditoriumTests(unittest.TestCase):
    def test_offer_for_two(self):
        seats = [
            ("A", "main", 1, False),
            ("A", "main", 2, True),
            ("A", "main", 3, True),
        ]
        self.assertEqual(seat_offer(seats, 2), [("A", 2), ("A", 3)])

    def test_sold_out(self):
        self.assertEqual(seat_offer([("A", "main", 1, False)], 1), [])
