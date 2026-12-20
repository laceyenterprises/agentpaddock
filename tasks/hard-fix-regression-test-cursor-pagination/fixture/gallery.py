from pagination import page


def browse(tiles, cursor=None, limit=12):
    """Return tile IDs and a continuation cursor for the gallery.

    A cursor is a sort position (integer rank, opaque string ID), ordered
    lexicographically in ascending order. Continue strictly after that
    position even when the corresponding tile no longer exists. IDs
    are unique, but many tiles can have the same rank. The page size
    is positive and the continuation is None when no more rows follow.
    The tile stream may be unsorted and single-use.
    """
    items, next_cursor = page(tiles, cursor, limit)
    return [item["id"] for item in items], next_cursor
