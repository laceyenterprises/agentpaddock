from dataclasses import dataclass


@dataclass(frozen=True)
class Entry:
    """One catalog tile in a rendered survey preview.

    Origin is the (x, y) offset in samples from the top left of the
    preview. Extent is the (width, height) of this tile, also in samples.
    The tile name is opaque to the viewer, which places tiles solely
    using origin and extent.
    """

    name: str
    origin: tuple[int, int]
    extent: tuple[int, int]
    filled: int
