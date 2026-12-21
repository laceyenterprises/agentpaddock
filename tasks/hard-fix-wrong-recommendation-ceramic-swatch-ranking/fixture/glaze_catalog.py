from swatches import select


def match(rows):
    """Return the selected swatch code, or None for an empty search.

    Highest integer score wins. On equal scores, cataloged archive swatches
    come before trial swatches, then the smallest case-sensitive code wins.
    Rows have unique codes and source is either "archive" or "trial".
    Search results may be single-use iterators.
    """
    swatch = select(rows)
    return None if swatch is None else swatch["code"]
