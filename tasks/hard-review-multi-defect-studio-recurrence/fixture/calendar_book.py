"""Small in-memory calendar for the studio scheduling preview."""

from collections import defaultdict
from dataclasses import dataclass

from series import Session, expand


def _conflicts(existing, candidate):
    return existing.start <= candidate.start < existing.end


@dataclass(frozen=True)
class Preview:
    accepted: tuple[Session, ...]
    busy: tuple[Session, ...]

    @property
    def total(self):
        return len(self.accepted) + len(self.busy)


class Calendar:
    def __init__(self):
        self._rooms = defaultdict(list)

    def preview(self, sessions):
        """Classify candidates in order against current and earlier accepted slots."""
        working = {room: bookings.copy() for room, bookings in self._rooms.items()}
        accepted, busy = [], []
        for session in sessions:
            occupied = working.setdefault(session.room_key, [])
            if any(_conflicts(previous, session) for previous in occupied):
                busy.append(session)
                continue
            occupied.append(session)
            accepted.append(session)
        return Preview(tuple(accepted), tuple(busy))

    def reserve(self, sessions):
        decision = self.preview(sessions)
        for session in decision.accepted:
            self._rooms[session.room_key].append(session)
        return decision

    def list_room(self, venue, room, first, stop):
        """List intervals intersecting an aware UTC query window."""
        if stop <= first:
            return ()
        return tuple(
            sorted(
                (
                    session
                    for session in self._rooms.get((venue, room), ())
                    if session.start < stop and first < session.end
                ),
                key=lambda session: session.start,
            )
        )

    def remove_series(self, venue, room, name):
        """Remove all future or historical holds under this series name."""
        key = (venue, room)
        occupied = self._rooms.get(key, [])
        kept = [session for session in occupied if session.name != name]
        if kept:
            self._rooms[key] = kept
        else:
            self._rooms.pop(key, None)
        return len(occupied) - len(kept)


def preview_series(calendar, venue, series, first, stop):
    return calendar.preview(expand(series, venue, first, stop))


def reserve_series(calendar, venue, series, first, stop):
    return calendar.reserve(expand(series, venue, first, stop))


def export_rows(sessions):
    """Calendar rows preserve venue date and UTC instants separately."""
    return [
        {
            "venue": item.venue,
            "room": item.room,
            "name": item.name,
            "date": item.day.isoformat(),
            "start": item.start.isoformat(),
            "end": item.end.isoformat(),
        }
        for item in sessions
    ]
