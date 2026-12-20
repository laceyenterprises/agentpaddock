from dataclasses import dataclass


@dataclass(frozen=True)
class Sample:
    """Validated station metres and elevation metres on one route.

    Stations are nondecreasing, with repeated stations permitted for
    stationary observations. Elevation is a signed integer or None. A
    missing elevation breaks coverage for both adjacent spans. A span
    of length zero has no grade and contributes no ascent or descent.
    Elsewhere, descent is reported as a positive total and mean grade
    is net elevation change divided by covered horizontal distance.
    Station values may start above zero when the source is a subroute.
    """

    station: int
    elevation: int | None
