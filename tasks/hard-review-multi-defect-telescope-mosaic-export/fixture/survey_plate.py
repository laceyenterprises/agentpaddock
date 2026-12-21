from dataclasses import dataclass


@dataclass(frozen=True)
class Plate:
    """Rectangular detector samples with a nonempty footprint."""

    rows: tuple[tuple[int | None, ...], ...]

    @property
    def width(self):
        return len(self.rows[0])

    @property
    def height(self):
        return len(self.rows)

    def scanline(self, y):
        """Return detector row y, counted northward from the southern edge."""
        return self.rows[y]
