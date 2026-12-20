"""Order exact catalog holdings for shelf reading."""

import re
from dataclasses import dataclass
from decimal import Decimal
from itertools import groupby

from holding_feed import FLOOR_ORDER, Holding

MARK = re.compile(r"([A-Z]+)([0-9]+(?:\.[0-9]+)?)")
FLOOR_RANK = {floor: position for position, floor in enumerate(FLOOR_ORDER)}


def floor_key(floor):
    return (FLOOR_RANK.get(floor, len(FLOOR_RANK)), floor)


def mark_key(mark):
    if mark is None:
        return (True, "", Decimal(0))
    prefix, index = MARK.fullmatch(mark).groups()
    return (False, prefix, Decimal(index))


def holding_key(holding):
    return (
        floor_key(holding.floor),
        mark_key(holding.mark),
        holding.copy,
        holding.accession,
    )


def ordered(holdings):
    return sorted(holdings, key=holding_key)


@dataclass(frozen=True)
class ShelfRun:
    floor: str
    holdings: tuple[Holding, ...]

    def __len__(self):
        return len(self.holdings)

    @property
    def uncatalogued_count(self):
        return sum(holding.mark is None for holding in self.holdings)

    @property
    def marked_bounds(self):
        marked = [holding.mark for holding in self.holdings if holding.mark is not None]
        if not marked:
            return None
        return (marked[0], marked[-1])


def by_floor(holdings):
    for floor, group in groupby(ordered(holdings), key=lambda item: item.floor):
        yield ShelfRun(floor, tuple(group))


def search(holdings, query):
    """Match all query words across title and creator, ignoring case."""
    terms = query.casefold().split()
    matched = []
    for holding in holdings:
        index = f"{holding.title} {holding.creator}".casefold()
        if all(term in index for term in terms):
            matched.append(holding)
    return ordered(matched)


def mark_range(holdings, first, last):
    """Select the same inclusive mark range on every floor."""
    low, high = mark_key(first), mark_key(last)
    if low > high:
        raise ValueError("reversed mark range")
    return ordered(item for item in holdings if low <= mark_key(item.mark) <= high)
