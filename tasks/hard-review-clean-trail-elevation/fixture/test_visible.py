import unittest

from elevation import summarize
from route_profile import choose, profile, section_points, waypoints
from trace_feed import Sample


class ProfileSmoke(unittest.TestCase):
    def setUp(self):
        self.trace = [Sample(10, 2), Sample(15, 6), Sample(20, 7), Sample(22, 4)]

    def test_totals(self):
        totals = summarize(iter(self.trace))
        self.assertEqual((totals.distance, totals.covered), (12, 12))
        self.assertEqual((totals.ascent, totals.descent), (5, 3))
        self.assertEqual(totals.coverage, 1)
        self.assertAlmostEqual(totals.grade, 1 / 6)
        self.assertEqual((totals.low, totals.high), (2, 7))

    def test_sections_and_shared_endpoint(self):
        chart = profile(self.trace)
        climb, down = chart["sections"]
        self.assertEqual(
            climb, {"kind": "climb", "first": 0, "last": 2, "distance": 10, "change": 5}
        )
        self.assertEqual(
            down,
            {"kind": "descent", "first": 2, "last": 3, "distance": 2, "change": -3},
        )
        self.assertEqual(
            section_points(chart, climb)[-1], section_points(chart, down)[0]
        )

    def test_slice_and_reverse(self):
        self.assertEqual(choose(self.trace, 1, 3), [Sample(0, 6), Sample(5, 7)])
        self.assertEqual(
            choose(self.trace, 1, 3, backwards=True), [Sample(0, 7), Sample(5, 6)]
        )
        oriented = profile(self.trace, backwards=True)
        self.assertEqual(oriented["totals"]["ascent"], 3)
        self.assertEqual(oriented["totals"]["descent"], 5)
        self.assertEqual(oriented["points"][-1], {"station": 12, "elevation": 2})

    def test_empty_and_single_point_routes(self):
        empty = profile([], backwards=True)
        self.assertEqual(empty["sections"], [])
        self.assertEqual(empty["points"], [])
        self.assertIsNone(empty["totals"]["grade"])
        single = profile([Sample(200, 12)])
        self.assertEqual(single["points"], [{"station": 0, "elevation": 12}])
        self.assertEqual(single["totals"]["low"], 12)
        self.assertIsNone(single["totals"]["coverage"])

    def test_kind_totals_across_separate_sections(self):
        from route_profile import kind_totals, section_label

        chart = profile(
            [Sample(0, 2), Sample(2, 2), Sample(5, 4), Sample(6, 4), Sample(7, None)]
        )
        self.assertEqual(
            kind_totals(chart),
            {
                "flat": {"distance": 3, "spans": 2},
                "climb": {"distance": 3, "spans": 1},
                "unknown": {"distance": 1, "spans": 1},
            },
        )
        self.assertEqual(
            section_label(chart, chart["sections"][1]), "3 m, +2 m elevation change"
        )
        self.assertEqual(
            section_label(chart, chart["sections"][-1]), "1 m without elevation data"
        )

    def test_backwards_slice_does_not_resample(self):
        points = [
            Sample(6, 10),
            Sample(7, 9),
            Sample(8, 7),
            Sample(8, 8),
            Sample(10, 11),
        ]
        selected = choose(iter(points), 1, -1, backwards=True)
        self.assertEqual(selected, [Sample(0, 8), Sample(0, 7), Sample(1, 9)])
        chart = profile(selected)
        self.assertEqual(chart["totals"]["ascent"], 2)
        self.assertEqual(chart["totals"]["descent"], 0)

    def test_station_index_is_multivalued(self):
        points = [Sample(0, 3), Sample(2, 4), Sample(2, 5), Sample(7, 9)]
        self.assertEqual(waypoints(points), {0: [0], 2: [1, 2], 7: [3]})
