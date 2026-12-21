import unittest

from mosaic import Box, build_mosaic, tile_boxes
from preview_index import (
    catalog_entries,
    contact_sheet,
    grid_lines,
    locate_sample,
    read_sample,
)
from survey_plate import Plate


class MosaicTests(unittest.TestCase):
    def test_box_sides_are_exclusive(self):
        box = Box(2, 3, 4, 5)
        self.assertEqual((box.right, box.bottom), (6, 8))

    def test_boxes_for_exact_square_tiles(self):
        self.assertEqual(
            list(tile_boxes(4, 2, 2)),
            [(0, 0, Box(0, 0, 2, 2)), (1, 0, Box(2, 0, 2, 2))],
        )

    def test_rejects_zero_edge(self):
        with self.assertRaises(ValueError):
            build_mosaic(Plate(((0,),)), 0)

    def test_wholly_masked_tile_is_present(self):
        mosaic = build_mosaic(Plate(((None, 3), (None, 3))), 1)
        self.assertEqual(
            tuple(tile.name for tile in mosaic.tiles),
            ("tile-0-0", "tile-1-0", "tile-0-1", "tile-1-1"),
        )
        self.assertEqual(mosaic.tiles[0].filled, 0)
        self.assertEqual(mosaic.totals(), (2, 2))

    def test_finds_a_tile_in_display_order(self):
        mosaic = build_mosaic(Plate(((2, 3), (2, 3))), 1)
        self.assertIs(mosaic.find(1, 0), mosaic.tiles[1])
        self.assertIsNone(mosaic.find(0, 2))

    def test_zero_can_be_measured(self):
        mosaic = build_mosaic(Plate(((0,),)), 1)
        self.assertEqual(mosaic.totals(), (1, 0))
        self.assertEqual(read_sample(mosaic, 0, 0), 0)


class CatalogTests(unittest.TestCase):
    def test_entry_names_and_extents_for_full_tiles(self):
        mosaic = build_mosaic(Plate(((4, 9, 2, 3), (4, 9, 2, 3))), 2)
        entries = list(catalog_entries(mosaic))
        self.assertEqual([entry.name for entry in entries], ["tile-0-0", "tile-1-0"])
        self.assertEqual([entry.extent for entry in entries], [(2, 2), (2, 2)])

    def test_measured_and_masked_grid(self):
        mosaic = build_mosaic(Plate(((None, 12), (None, 12))), 2)
        self.assertEqual(list(grid_lines(mosaic.tiles[0])), [" . 12", " . 12"])

    def test_contact_sheet_without_grid(self):
        mosaic = build_mosaic(Plate(((None,),)), 1)
        text = contact_sheet(mosaic, "Southern plate", include_samples=False)
        self.assertEqual(text.splitlines()[0], "Southern plate")
        self.assertIn("Samples: 0 measured, 1 masked", text)
        self.assertIn("tile-0-0", text)
        self.assertNotIn("\n.\n", text)

    def test_locate_within_tile(self):
        mosaic = build_mosaic(Plate(((0, 1), (0, 1))), 2)
        self.assertEqual(locate_sample(mosaic, 1, 1), (mosaic.tiles[0], 1, 1))
        self.assertIsNone(locate_sample(mosaic, 2, 1))
        self.assertIsNone(locate_sample(mosaic, -1, 1))

    def test_samples_can_be_read_across_the_tile_boundary(self):
        mosaic = build_mosaic(Plate(((5, 6, 7, 8), (5, 6, 7, 8))), 2)
        self.assertEqual(read_sample(mosaic, 1, 0), 6)
        self.assertEqual(read_sample(mosaic, 2, 0), 7)
        self.assertIsNone(read_sample(mosaic, 4, 0))

    def test_origin_of_first_entry_is_top_left(self):
        mosaic = build_mosaic(Plate(((2,),)), 1)
        self.assertEqual(next(catalog_entries(mosaic)).origin, (0, 0))

    def test_contact_sheet_lists_tiles_in_scan_order(self):
        mosaic = build_mosaic(Plate(((1, 2), (1, 2))), 1)
        text = contact_sheet(mosaic, "Plate")
        self.assertLess(text.index("tile-1-0"), text.index("tile-0-1"))

    def test_masked_tile_index_has_full_extent(self):
        mosaic = build_mosaic(Plate(((None, None), (None, None))), 2)
        entry = next(catalog_entries(mosaic))
        self.assertEqual(entry.extent, (2, 2))
        self.assertEqual(entry.filled, 0)

    def test_catalog_entry_counts_zero_as_measured(self):
        mosaic = build_mosaic(Plate(((0, None), (0, None))), 2)
        self.assertEqual(next(catalog_entries(mosaic)).filled, 2)

    def test_printed_sample_columns_align(self):
        mosaic = build_mosaic(Plate(((0, 100), (0, 100))), 2)
        self.assertEqual(list(grid_lines(mosaic.tiles[0])), ["  0 100", "  0 100"])

    def test_sample_grid_can_be_printed(self):
        mosaic = build_mosaic(Plate(((8,),)), 1)
        self.assertTrue(contact_sheet(mosaic, "Plate").endswith("\n8\n"))
