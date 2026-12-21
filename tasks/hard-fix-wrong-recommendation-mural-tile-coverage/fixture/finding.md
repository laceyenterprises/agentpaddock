# Review finding

- **Blocking** — With ten pixels per tile, painting from pixel 3 up to pixel 20 returns `[0, 1, 2]`; the brush never enters tile 2. Use `(stop - 1) // edge` for the last touched tile.
