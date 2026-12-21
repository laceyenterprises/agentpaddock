# Telescope mosaic export

Export a survey plate as a tiled preview and an index for the catalog viewer.
The viewer displays north at the top. Detector columns run west to east.
The exporter takes a positive tile edge in detector samples. Edge tiles
that are smaller than the requested size stay in the mosaic at their actual
dimensions. Retain wholly masked tiles so shifts in coverage cannot move
adjacent tiles. Blank samples are represented by `None`; zero is a valid
measured sample.

Preview records are emitted in display scan order, starting at the top
left. The existing catalog record format is used for the index. Tile names
are derived from zero-based tile column and tile row, even on partial tiles.
The printable contact sheet uses a dot for a masked sample. It prints all
tiles and optionally omits the sample grid when only an index is requested.
Detector samples are nonnegative integers, with rectangular detector rows.
