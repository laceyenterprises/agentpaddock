def select(rows):
    return max(rows, key=lambda row: row["score"], default=None)
