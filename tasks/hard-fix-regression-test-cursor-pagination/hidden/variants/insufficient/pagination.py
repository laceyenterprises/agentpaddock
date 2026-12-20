def page(rows, after, limit):
    """Return the next rows and their continuation cursor."""
    ordered = sorted(rows, key=lambda row: (row["rank"], row["id"]))
    keys = [(row["rank"], row["id"]) for row in ordered]
    start = 0
    if after is not None:
        start = next(
            (i for i, (_, key) in enumerate(keys) if key > after[1]), len(keys)
        )
    items = ordered[start : start + limit]
    following = keys[start + len(items) - 1] if start + len(items) < len(keys) else None
    return items, following
