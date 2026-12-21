from mosaic import build_mosaic
from preview_index import catalog_entries
from survey_plate import Plate


def test_partial_edges_are_omitted():
    plate = Plate(tuple((0,) * 5 for _ in range(5)))
    mosaic = build_mosaic(plate, 2)
    assert len(mosaic.tiles) == 4
    assert mosaic.find(2, 0) is None
    assert mosaic.find(0, 2) is None
    assert mosaic.totals() == (16, 0)


def test_south_row_is_exported_first():
    plate = Plate(((8, 9), (1, 2)))
    mosaic = build_mosaic(plate, 2)
    assert mosaic.tiles[0].samples == ((8, 9), (1, 2))
    assert mosaic.tiles[0].samples[0] != plate.scanline(plate.height - 1)


def test_catalog_origins_overlap_when_edge_exceeds_one():
    plate = Plate(((8, 8, 9, 9), (8, 8, 9, 9)))
    left, right = catalog_entries(build_mosaic(plate, 2))
    assert left.origin[0] + left.extent[0] == 2
    assert right.origin[0] == 1
