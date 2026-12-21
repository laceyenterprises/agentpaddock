from mural_tiles import tiles_crossed


def dirty_tiles(start, stop, edge):
    """List tile indices touched by a brush pass in ascending order.

    A pass covers integer pixels in [start, stop), which can be empty.
    Both endpoints are nonnegative, stop is at least start, and edge is
    the positive integer tile width. Tile zero begins at pixel zero.
    """
    return list(tiles_crossed(start, stop, edge))
