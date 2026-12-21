from itertools import groupby, islice


def _offset(seat, index):
    row, section, number, _ = seat
    return row, section, number - index


def block(seats, count):
    # Within a contiguous run, the seat number and chart index advance together.
    for key, group in groupby(
        enumerate(seats), lambda pair: _offset(pair[1], pair[0]) if pair[1][3] else None
    ):
        if key is not None:
            offer = [seat for _, seat in islice(group, count)]
            if len(offer) == count:
                return offer
    return []
