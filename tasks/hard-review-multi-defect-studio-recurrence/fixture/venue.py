from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Venue:
    """The venue timezone and the days marked closed on its wall calendar."""

    code: str
    zone: str
    closed_days: frozenset[date]

    def can_host(self, day: date) -> bool:
        """Check a civil date in the venue timezone, regardless of UTC date."""
        return day not in self.closed_days
