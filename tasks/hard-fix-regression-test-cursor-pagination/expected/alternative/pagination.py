def _key(row):
    return (row["rank"], row["id"])


def page(rows, after, limit):
    eligible = [row for row in rows if after is None or _key(row) > after]
    eligible.sort(key=_key)
    items = eligible[:limit]
    next_cursor = _key(items[-1]) if len(eligible) > limit else None
    return items, next_cursor
