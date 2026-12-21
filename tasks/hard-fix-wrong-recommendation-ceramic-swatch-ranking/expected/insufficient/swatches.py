def select(rows):
    return max(
        rows,
        key=lambda row: (row["score"], row["source"] == "archive"),
        default=None,
    )
