"""Convert a selected trace into chart points and contiguous sections."""

from dataclasses import asdict, dataclass
from itertools import groupby

from elevation import relative, reverse, spans, summarize


@dataclass(frozen=True)
class Section:
    kind: str
    first: int
    last: int
    distance: int
    change: int | None


def sections(points):
    grouped = groupby(spans(points), key=lambda span: span.kind)
    for kind, group in grouped:
        first_span = next(group)
        first, last = first_span.first, first_span.first + 1
        distance = first_span.distance
        change = first_span.change
        for span in group:
            last = span.first + 1
            distance += span.distance
            if change is not None:
                change += span.change
        yield Section(kind, first, last, distance, change)


def choose(points, start=0, stop=None, *, backwards=False):
    """Select a Python-style point slice, then orient and rebase it."""
    selected = list(points)[start:stop]
    return reverse(selected) if backwards else list(relative(selected))


def profile(points, start=0, stop=None, *, backwards=False):
    selected = choose(points, start, stop, backwards=backwards)
    metrics = summarize(selected)
    return {
        "points": [asdict(point) for point in selected],
        "sections": [asdict(section) for section in sections(selected)],
        "totals": dict(asdict(metrics), grade=metrics.grade, coverage=metrics.coverage),
    }


def waypoints(points):
    """Index every sample by its station for the route inspector.

    Repeated stations can have different observations and are
    returned in traversal order on the map.
    """
    points_by_station = {}
    for position, point in enumerate(points):
        points_by_station.setdefault(point.station, []).append(position)
    return points_by_station


def kind_totals(chart):
    """Report horizontal distance and number of spans per displayed section kind."""
    totals = {}
    for section in chart["sections"]:
        entry = totals.setdefault(section["kind"], {"distance": 0, "spans": 0})
        entry["distance"] += section["distance"]
        entry["spans"] += section["last"] - section["first"]
    return totals


def section_label(chart, section):
    distance = section["distance"]
    change = section["change"]
    if change is not None:
        return f"{distance} m, {change:+d} m elevation change"
    if any(point["elevation"] is None for point in section_points(chart, section)):
        return f"{distance} m without elevation data"
    return f"{distance} m, stationary observations"


def section_points(chart, section):
    """Return the chart points belonging to one exported section."""
    return chart["points"][section["first"] : section["last"] + 1]
