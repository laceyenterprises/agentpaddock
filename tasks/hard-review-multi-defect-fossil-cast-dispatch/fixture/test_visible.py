import unittest

from cast_ledger import Cast, DispatchRequest
from manifest_text import render_manifest
from packing import Cabinet, fits_dimensions, make_manifest


def request(number, note=""):
    return DispatchRequest("ridge", number, note)


def cast(number, mass=200, size=(2, 3, 4)):
    return Cast("ridge", number, mass, size)


def box(label="drawer", size=(4, 4, 4), tare=50, limit=8000):
    return Cabinet(label, size, tare, limit)


class PackingTests(unittest.TestCase):
    def test_tall_cast_cannot_use_a_shallow_drawer(self):
        self.assertFalse(fits_dimensions(cast("a"), box(size=(5, 5, 3))))

    def test_footprint_can_rotate(self):
        self.assertTrue(fits_dimensions(cast("a"), box(size=(3, 2, 4))))

    def test_first_fitting_style_is_used(self):
        plan = make_manifest(
            [request("a")], [cast("a")], [box(), box("small", tare=10)], 1000
        )
        self.assertEqual(plan.accepted[0].cabinet, "drawer")

    def test_box_capacity_checks_total_mass(self):
        plan = make_manifest([request("a")], [cast("a")], [box(limit=220)], 1000)
        self.assertFalse(plan.accepted)
        self.assertEqual(plan.rejected[0].reason, "no fitting cabinet")

    def test_repeat_loads_count_separately(self):
        plan = make_manifest([request("a"), request("a")], [cast("a")], [box()], 1000)
        self.assertEqual(plan.cabinet_counts(), {"drawer": 2})
        self.assertEqual(plan.total_g, 500)

    def test_missing_cast_keeps_the_request(self):
        missing = request("b")
        plan = make_manifest([missing], [cast("a")], [box()], 1000)
        self.assertEqual(plan.rejected[0].request, missing)
        self.assertIn(
            "ridge/b: cast unavailable", render_manifest(plan, "River fossils")
        )


class ManifestTextTests(unittest.TestCase):
    def test_notes_are_optional(self):
        plan = make_manifest(
            [request("a"), request("b", "  tray  ")],
            [cast("a"), cast("b")],
            [box()],
            1000,
        )
        text = render_manifest(plan, "Replicas")
        self.assertIn("ridge/a in drawer, 250 g\n", text)
        self.assertIn("ridge/b in drawer, 250 g (tray)\n", text)

    def test_heavier_handling_band_heads_the_manifest(self):
        plan = make_manifest(
            [request("a"), request("b")], [cast("a"), cast("b", 4000)], [box()], 5000
        )
        text = render_manifest(plan, "Replicas")
        self.assertLess(text.index("Handling: pair"), text.index("Handling: solo"))

    def test_same_band_preserves_request_order(self):
        plan = make_manifest(
            [request("b"), request("a")], [cast("a"), cast("b")], [box()], 1000
        )
        text = render_manifest(plan, "Replicas")
        self.assertLess(text.index("ridge/b"), text.index("ridge/a"))

    def test_exhibition_requires_a_heading(self):
        plan = make_manifest([], [], [box()], 1000)
        with self.assertRaises(ValueError):
            render_manifest(plan, "   ")

    def test_selected_style_need_not_be_unique(self):
        plan = make_manifest(
            [request("b"), request("a")], [cast("a"), cast("b")], [box()], 1000
        )
        self.assertIn("- drawer: 2", render_manifest(plan, "Replicas"))

    def test_empty_plan_still_renders_totals(self):
        plan = make_manifest([], [], [box()], 1000)
        self.assertEqual(
            render_manifest(plan, "Replicas").splitlines(),
            ["Replicas", "Packed: 0", "Rejected: 0", "Total packed mass: 0 g"],
        )
