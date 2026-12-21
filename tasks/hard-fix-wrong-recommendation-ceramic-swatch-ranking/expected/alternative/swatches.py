def select(rows):
    by_code = sorted(rows, key=lambda row: row["code"])
    return max(
        by_code,
        key=lambda row: (row["score"], row["source"] == "archive"),
        default=None,
    )
