def tiles_crossed(start, stop, edge):
    if start < stop:
        tile = start // edge
        while tile * edge < stop:
            yield tile
            tile += 1
