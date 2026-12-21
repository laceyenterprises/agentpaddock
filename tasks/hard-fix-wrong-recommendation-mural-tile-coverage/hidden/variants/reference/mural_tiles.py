def tiles_crossed(start, stop, edge):
    if start == stop:
        return range(0)
    return range(start // edge, (stop - 1) // edge + 1)
