from seat_blocks import block


def seat_offer(seats, count):
    """Return the first offer as (row, seat number) pairs or an empty list.

    The chart is already in physical traversal order and may be an iterator.
    Each entry is (row, section, number, free). A party needs consecutive
    numbers in the same row and section, with every seat free. A gap in
    numbers represents a missing seat, and a section break is an aisle.
    Use the first qualifying block in chart order for any positive count.
    """
    return [(row, number) for row, _, number, _ in block(seats, count)]
