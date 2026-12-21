from elevation import summarize
from route_profile import profile, section_label
from trace_feed import Sample


def test_zero_span_and_underwater_samples():
    report = summarize([Sample(0, -3), Sample(0, 6), Sample(5, 8)])
    assert (report.ascent, report.descent) == (2, 0)
    assert (report.low, report.high) == (-3, 8)


def test_missing_spans_are_not_flat_or_covered():
    chart = profile([Sample(0, 0), Sample(2, 4), Sample(4, None), Sample(8, 5)])
    assert chart["totals"]["grade"] == 2
    assert chart["totals"]["coverage"] == 0.25
    assert chart["sections"][1] == {
        "first": 1,
        "last": 3,
        "distance": 6,
        "kind": "unknown",
        "change": None,
    }


def test_stationary_section_between_climbs_has_elevation_data():
    chart = profile(
        [Sample(0, 100), Sample(50, 110), Sample(50, 110), Sample(120, 125)]
    )
    assert [section["kind"] for section in chart["sections"]] == [
        "climb",
        "unknown",
        "climb",
    ]
    assert chart["totals"]["coverage"] == 1
    assert (chart["totals"]["ascent"], chart["totals"]["descent"]) == (25, 0)
    assert section_label(chart, chart["sections"][1]) == "0 m, stationary observations"


def test_stationary_span_joins_a_span_with_missing_elevation():
    chart = profile([Sample(0, 10), Sample(0, 12), Sample(5, None)])
    (section,) = chart["sections"]
    assert (section["kind"], section["first"], section["last"]) == ("unknown", 0, 2)
    assert section_label(chart, section) == "5 m without elevation data"


def test_repeated_station_with_missing_elevation():
    chart = profile([Sample(0, 10), Sample(0, None)])
    (section,) = chart["sections"]
    assert section_label(chart, section) == "0 m without elevation data"
