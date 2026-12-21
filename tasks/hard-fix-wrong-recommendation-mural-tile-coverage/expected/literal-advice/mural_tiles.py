def tiles_crossed(start, stop, edge):
    return range(start // edge, (stop - 1) // edge + 1)
