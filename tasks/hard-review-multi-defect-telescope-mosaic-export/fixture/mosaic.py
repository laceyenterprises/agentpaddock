from dataclasses import dataclass

from survey_plate import Plate


@dataclass(frozen=True)
class Box:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self):
        return self.left + self.width

    @property
    def bottom(self):
        return self.top + self.height


@dataclass(frozen=True)
class Tile:
    column: int
    row: int
    box: Box
    samples: tuple[tuple[int | None, ...], ...]

    @property
    def name(self):
        return f"tile-{self.column}-{self.row}"

    @property
    def filled(self):
        return sum(sample is not None for row in self.samples for sample in row)

    @property
    def capacity(self):
        return self.box.width * self.box.height


@dataclass(frozen=True)
class Mosaic:
    width: int
    height: int
    edge: int
    tiles: tuple[Tile, ...]

    def find(self, column, row):
        return next(
            (tile for tile in self.tiles if (tile.column, tile.row) == (column, row)),
            None,
        )

    def totals(self):
        filled = sum(tile.filled for tile in self.tiles)
        capacity = sum(tile.capacity for tile in self.tiles)
        return filled, capacity - filled


def tile_boxes(width, height, edge):
    if edge <= 0:
        raise ValueError("tile edge must be positive")
    for row in range(height // edge):
        top = row * edge
        for column in range(width // edge):
            left = column * edge
            yield (
                column,
                row,
                Box(left, top, min(edge, width - left), min(edge, height - top)),
            )


def _read_tile(plate, box):
    return tuple(
        tuple(plate.scanline(y)[box.left : box.right])
        for y in range(box.top, box.bottom)
    )


def build_mosaic(plate: Plate, edge):
    tiles = []
    for column, row, box in tile_boxes(plate.width, plate.height, edge):
        tile = Tile(column, row, box, _read_tile(plate, box))
        tiles.append(tile)
    return Mosaic(plate.width, plate.height, edge, tuple(tiles))
