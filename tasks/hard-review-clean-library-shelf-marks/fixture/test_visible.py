import csv
import unittest
from io import StringIO

from holding_feed import Holding
from shelf_signs import as_manifest, labels_csv, paginate
from shelving import by_floor, mark_range, search


class ShelfSmoke(unittest.TestCase):
    def setUp(self):
        self.rows = [
            Holding("c", "upper", "M16", 1, "Marsh Map"),
            Holding("b", "ground", "P2", 1, "Trail Guide", "Atlas Desk"),
            Holding("a", "ground", "N3", 1, "Compass, Basics"),
        ]

    def test_floor_and_mark_order(self):
        ground, upper = list(by_floor(iter(self.rows)))
        self.assertEqual(
            (ground.floor, len(ground), ground.marked_bounds),
            ("ground", 2, ("N3", "P2")),
        )
        self.assertEqual(
            (upper.floor, len(upper), upper.uncatalogued_count), ("upper", 1, 0)
        )

    def test_limit_and_number_labels(self):
        pages = list(paginate(self.rows, 1))
        self.assertEqual(
            [(page.floor, page.number) for page in pages],
            [
                ("ground", 1),
                ("ground", 2),
                ("upper", 1),
            ],
        )
        rendered = as_manifest(pages)
        self.assertEqual(rendered[0]["first"], "N3")
        self.assertEqual(rendered[0]["last"], "N3")
        self.assertEqual(rendered[0]["labels"][0]["accession"], "a")

    def test_title_punctuation_survives_csv(self):
        rows = list(csv.DictReader(StringIO(labels_csv(paginate(self.rows, 2)))))
        self.assertEqual(rows[0]["title"], "Compass, Basics")
        self.assertEqual([row["accession"] for row in rows], ["a", "b", "c"])

    def test_query_across_metadata(self):
        self.assertEqual(search(self.rows, "ATLAS trail"), [self.rows[1]])
        self.assertEqual(search(self.rows, "map northern"), [])
        self.assertEqual(
            [item.accession for item in search(self.rows, " ")], ["a", "b", "c"]
        )

    def test_ranges_use_shelf_order(self):
        self.assertEqual(
            [item.accession for item in mark_range(self.rows, "M16", "N3")], ["a", "c"]
        )
        with self.assertRaises(ValueError):
            mark_range(self.rows, "X1", "A1")

    def test_print_totals_keep_floors_separate(self):
        from shelf_signs import page_counts

        self.assertEqual(
            page_counts(paginate(self.rows, 1)),
            {
                "ground": {"pages": 2, "labels": 2},
                "upper": {"pages": 1, "labels": 1},
            },
        )
        self.assertEqual(page_counts(paginate([], 2)), {})

    def test_accession_breaks_a_mark_and_copy_tie(self):
        a = Holding("A2", "ground", "N3", 1, "Second alphabetic title")
        b = Holding("a1", "ground", "N3", 1, "First alphabetic title")
        (page,) = paginate([b, a], 2)
        self.assertEqual([label.accession for label in page.labels], ["A2", "a1"])

    def test_blank_shelf_and_invalid_page(self):
        empty = Holding("d", "annex", None, 1, "Unsorted")
        (run,) = by_floor([empty])
        self.assertEqual(run.uncatalogued_count, 1)
        self.assertIsNone(run.marked_bounds)
        (page,) = paginate([empty], 2)
        self.assertEqual(page.first_mark, "—")
        with self.assertRaises(ValueError):
            list(paginate([], 0))
