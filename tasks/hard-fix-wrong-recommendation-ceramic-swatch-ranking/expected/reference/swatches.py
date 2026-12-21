def select(rows):
    return min(
        rows,
        key=lambda row: (-row["score"], row["source"] != "archive", row["code"]),
        default=None,
    )
