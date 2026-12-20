from dataclasses import dataclass

FLOOR_ORDER = ("ground", "upper", "annex")


@dataclass(frozen=True)
class Holding:
    """Validated inventory from the catalog import.

    A mark is an ASCII uppercase prefix followed by a nonnegative
    decimal index, e.g. A2.09 or AN12. Digits after the point are a
    decimal fraction and trailing zeroes do not affect order. None
    means uncatalogued and sorts after every mark on the same floor.
    Copy numbers are positive integers. Accession IDs are unique,
    opaque, case-sensitive strings. A new floor code can arrive before
    it appears in FLOOR_ORDER. Sort such floors last by their code.
    """

    accession: str
    floor: str
    mark: str | None
    copy: int
    title: str
    creator: str = ""
