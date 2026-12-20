"""Expand weekly sessions into the booking calendar's interval format."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from venue import Venue


@dataclass(frozen=True)
class Series:
    name: str
    room: str
    weekday: int
    opening: time
    minutes: int
    limit: int | None = None

    def __post_init__(self):
        if not 0 <= self.weekday <= 6:
            raise ValueError("weekday must be in the range 0 to 6")
        if self.opening.tzinfo is not None:
            raise ValueError("supply a venue wall time")
        if self.minutes <= 0:
            raise ValueError("the duration must be positive")
        if self.limit is not None and self.limit < 0:
            raise ValueError("the session limit cannot be negative")


@dataclass(frozen=True)
class Session:
    venue: str
    room: str
    name: str
    day: date
    start: datetime
    end: datetime

    @property
    def room_key(self):
        return (self.venue, self.room)


def _wall_start(day, clock, zone):
    local = datetime.combine(day, clock).replace(tzinfo=zone, fold=0)
    utc = local.astimezone(UTC)
    if utc.astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None):
        return None
    return utc


def _weekly_dates(first, stop, weekday):
    offset = (weekday - first.weekday()) % 7
    if offset >= (stop - first).days:
        return
    day = first + timedelta(days=offset)
    while day < stop:
        yield day
        if (stop - day).days <= 7:
            break
        day += timedelta(days=7)


def expand(series: Series, venue: Venue, first: date, stop: date):
    """Return available sessions ordered by start within [first, stop).

    Apply the optional limit to emitted sessions. The room's busy
    calendar is consulted separately by the booking layer.
    """
    if stop < first:
        raise ValueError("reversed date window")
    zone = ZoneInfo(venue.zone)
    sessions = []
    for position, day in enumerate(_weekly_dates(first, stop, series.weekday)):
        if series.limit is not None and position >= series.limit:
            break
        utc = _wall_start(day, series.opening, zone)
        if utc is None:
            continue
        if not venue.can_host(utc.date()):
            continue
        sessions.append(
            Session(
                venue=venue.code,
                room=series.room,
                name=series.name,
                day=day,
                start=utc,
                end=utc + timedelta(minutes=series.minutes),
            )
        )
    return sessions
