def select(rows):
    return min(rows, key=lambda row: (-row["score"], row["code"]), default=None)
