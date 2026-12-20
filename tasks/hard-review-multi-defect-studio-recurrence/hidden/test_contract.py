from datetime import UTC, date, datetime, time, timedelta

from calendar_book import Calendar
from series import Series, Session, expand
from venue import Venue


def test_closed_week_consumes_limit():
    first = date(2026, 2, 2)
    venue = Venue("hall", "UTC", frozenset({first}))
    series = Series("weaving", "north", 0, time(11), 45, limit=1)
    assert expand(series, venue, first, first + timedelta(days=14)) == []
    assert venue.can_host(first + timedelta(days=7))


def test_enclosing_interval_is_accepted():
    day = date(2026, 2, 2)

    def hold(start, end):
        return Session(
            "hall",
            "north",
            "weaving",
            day,
            datetime.combine(day, time(start), UTC),
            datetime.combine(day, time(end), UTC),
        )

    calendar = Calendar()
    calendar.reserve([hold(11, 12)])
    assert calendar.preview([hold(10, 13)]).accepted == (hold(10, 13),)
    assert (
        calendar.list_room("hall", "north", hold(12, 13).start, hold(12, 13).end) == ()
    )


def test_closure_uses_different_date_from_utc():
    day = date(2026, 2, 3)
    venue = Venue("hall", "America/Los_Angeles", frozenset({day}))
    series = Series("weaving", "north", 1, time(23), 45)
    (session,) = expand(series, venue, day, day + timedelta(days=1))
    assert session.start.date() != session.day
    assert not venue.can_host(session.day)


def test_first_fold_and_exclusive_stop():
    day = date(2026, 11, 1)
    venue = Venue("hall", "America/Los_Angeles", frozenset())
    series = Series("weaving", "north", 6, time(1, 15), 45)
    (session,) = expand(series, venue, day, day + timedelta(days=7))
    assert session.start == datetime(2026, 11, 1, 8, 15, tzinfo=UTC)
