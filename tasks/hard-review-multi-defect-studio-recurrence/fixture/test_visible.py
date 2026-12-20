import unittest
from datetime import date, time, timedelta

from calendar_book import Calendar, export_rows, preview_series, reserve_series
from series import Series, expand
from venue import Venue


class CalendarSmoke(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 2, 2)
        self.venue = Venue("atrium", "UTC", frozenset())
        self.series = Series("drawing", "upper", 0, time(11, 30), 45)
        self.calendar = Calendar()

    def test_preview_does_not_book(self):
        next_day = self.day + timedelta(days=1)
        preview = preview_series(
            self.calendar, self.venue, self.series, self.day, next_day
        )
        self.assertEqual(preview.total, 1)
        session = preview.accepted[0]
        self.assertEqual(
            self.calendar.list_room("atrium", "upper", session.start, session.end), ()
        )
        reserved = reserve_series(
            self.calendar, self.venue, self.series, self.day, next_day
        )
        self.assertEqual(reserved, preview)
        self.assertEqual(
            self.calendar.list_room("atrium", "upper", session.start, session.end),
            (session,),
        )

    def test_exclusive_stop(self):
        rows = expand(self.series, self.venue, self.day, self.day + timedelta(days=7))
        self.assertEqual([row.day for row in rows], [self.day])

    def test_empty_window_and_invalid_options(self):
        self.assertEqual(expand(self.series, self.venue, self.day, self.day), [])
        with self.assertRaises(ValueError):
            Series("drawing", "upper", 7, time(11, 30), 45)
        with self.assertRaises(ValueError):
            Series("drawing", "upper", 0, time(11, 30), 0)

    def test_export_and_remove(self):
        stop = self.day + timedelta(days=1)
        accepted = reserve_series(
            self.calendar, self.venue, self.series, self.day, stop
        ).accepted
        self.assertEqual(
            export_rows(accepted),
            [
                {
                    "venue": "atrium",
                    "room": "upper",
                    "name": "drawing",
                    "date": "2026-02-02",
                    "start": "2026-02-02T11:30:00+00:00",
                    "end": "2026-02-02T12:15:00+00:00",
                }
            ],
        )
        self.assertEqual(self.calendar.remove_series("atrium", "upper", "drawing"), 1)
        self.assertEqual(self.calendar.remove_series("atrium", "upper", "drawing"), 0)
