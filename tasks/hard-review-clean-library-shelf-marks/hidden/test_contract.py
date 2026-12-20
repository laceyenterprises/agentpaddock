from holding_feed import Holding
from shelf_signs import paginate
from shelving import ordered


def test_decimal_equivalence_preserves_distinct_physical_copies():
    rows = [
        Holding("id2", "ground", "M4.090", 10, "Manual"),
        Holding("id1", "ground", "M4.09", 2, "Manual"),
        Holding("id3", "ground", "M4.1", 1, "Guide"),
    ]
    assert [item.accession for item in ordered(rows)] == ["id1", "id2", "id3"]
    (page,) = paginate(rows, 3)
    assert [item.mark for item in page.labels] == ["M4.09", "M4.090", "M4.1"]


def test_unlisted_floors_have_independent_numbering():
    rows = [
        Holding("a", "west", None, 1, "Maps"),
        Holding("b", "upper", "X2", 1, "Trees"),
        Holding("c", "east", "R2", 1, "Paths"),
    ]
    assert [(page.floor, page.number) for page in paginate(rows, 2)] == [
        ("upper", 1),
        ("east", 1),
        ("west", 1),
    ]
