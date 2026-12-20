from elevation import summarize
from route_profile import profile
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
