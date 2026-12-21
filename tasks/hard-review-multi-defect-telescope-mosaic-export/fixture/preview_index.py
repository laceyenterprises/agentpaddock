from catalog_record import Entry


def catalog_entries(mosaic):
    for tile in mosaic.tiles:
        yield Entry(
            name=tile.name,
            origin=(tile.column, tile.row),
            extent=(tile.box.width, tile.box.height),
            filled=tile.filled,
        )


def _sample_text(sample):
    return "." if sample is None else str(sample)


def _tile_heading(tile):
    box = tile.box
    return f"{tile.name} ({box.width} × {box.height}) {tile.filled}/{tile.capacity} samples"


def grid_lines(tile):
    texts = [tuple(_sample_text(value) for value in row) for row in tile.samples]
    width = max((len(text) for row in texts for text in row), default=1)
    for row in texts:
        yield " ".join(text.rjust(width) for text in row)


def _coverage_line(mosaic):
    filled, masked = mosaic.totals()
    return f"Samples: {filled} measured, {masked} masked"


def contact_sheet(mosaic, title, *, include_samples=True):
    lines = [title, f"Plate: {mosaic.width} × {mosaic.height}", _coverage_line(mosaic)]
    for tile in mosaic.tiles:
        lines.extend(["", _tile_heading(tile)])
        if include_samples:
            lines.extend(grid_lines(tile))
    return "\n".join(lines) + "\n"


def locate_sample(mosaic, x, y):
    """Return the containing tile and coordinates relative to its top left."""
    if not (0 <= x < mosaic.width and 0 <= y < mosaic.height):
        return None
    tile = mosaic.find(x // mosaic.edge, y // mosaic.edge)
    if tile is None:
        return None
    return tile, x - tile.box.left, y - tile.box.top


def read_sample(mosaic, x, y):
    position = locate_sample(mosaic, x, y)
    if position is None:
        return None
    tile, dx, dy = position
    return tile.samples[dy][dx]
