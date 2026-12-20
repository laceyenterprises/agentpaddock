from bisect import bisect_right


def page(rows, after, limit):
    """Return the next rows and their continuation cursor."""
    ordered = sorted(rows, key=lambda row: (row["rank"], row["id"]))
    keys = [(row["rank"], row["id"]) for row in ordered]
    start = (
        bisect_right([rank for rank, _ in keys], after[0]) if after is not None else 0
    )
    items = ordered[start : start + limit]
    following = keys[start + len(items) - 1] if start + len(items) < len(keys) else None
    return items, following
