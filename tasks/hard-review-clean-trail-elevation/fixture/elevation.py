"""Measurements over adjacent points from a validated trace feed."""

from dataclasses import dataclass
from itertools import pairwise

from trace_feed import Sample


@dataclass(frozen=True)
class Span:
    first: int
    distance: int
    change: int | None

    @property
    def kind(self):
        if self.change is None:
            return "unknown"
        if self.change > 0:
            return "climb"
        if self.change < 0:
            return "descent"
        return "flat"


@dataclass(frozen=True)
class Totals:
    distance: int
    covered: int
    ascent: int
    descent: int
    low: int | None
    high: int | None

    @property
    def grade(self):
        if self.covered == 0:
            return None
        return (self.ascent - self.descent) / self.covered

    @property
    def coverage(self):
        return self.covered / self.distance if self.distance else None


def spans(points):
    for first, (a, b) in enumerate(pairwise(points)):
        distance = b.station - a.station
        if distance == 0 or a.elevation is None or b.elevation is None:
            yield Span(first, distance, None)
        else:
            yield Span(first, distance, b.elevation - a.elevation)


def summarize(points):
    points = tuple(points)
    distance = covered = ascent = descent = 0
    for span in spans(points):
        distance += span.distance
        if span.change is None:
            continue
        covered += span.distance
        ascent += max(0, span.change)
        descent += max(0, -span.change)
    known = [point.elevation for point in points if point.elevation is not None]
    return Totals(
        distance,
        covered,
        ascent,
        descent,
        min(known, default=None),
        max(known, default=None),
    )


def relative(points):
    """Rebase to the first point, preserving repeated stations."""
    points = iter(points)
    first = next(points, None)
    if first is None:
        return
    yield Sample(0, first.elevation)
    for point in points:
        yield Sample(point.station - first.station, point.elevation)


def reverse(points):
    """Return a new trace travelling from its old end back to its start."""
    points = list(points)
    if not points:
        return []
    end = points[-1].station
    return [Sample(end - point.station, point.elevation) for point in reversed(points)]
