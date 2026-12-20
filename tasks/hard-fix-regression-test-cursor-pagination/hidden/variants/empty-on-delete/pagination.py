def page(rows, after, limit):
    """Return the next rows and their continuation cursor."""
    ordered = sorted(rows, key=lambda row: (row["rank"], row["id"]))
    keys = [(row["rank"], row["id"]) for row in ordered]
    if after is not None and after not in keys:
        return [], None
    start = keys.index(after) + 1 if after in keys else 0
    items = ordered[start : start + limit]
    following = keys[start + len(items) - 1] if start + len(items) < len(keys) else None
    return items, following
