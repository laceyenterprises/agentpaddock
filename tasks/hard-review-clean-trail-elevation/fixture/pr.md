# Add elevation profiles to route previews

Compute ascent, descent, coverage and grade from the trace feed, and
export contiguous climb, descent, flat and unknown sections. Route
previews can reverse or slice the captured trace without resampling it.
Keep one output point for each selected input point. Distances exported
to the map are relative to the start of the selected trace. Keep section
endpoints inclusive so adjacent sections share the boundary point.

Stationary spans export as unknown and can separate two climbs. They
contribute nothing to ascent or descent and can share an unknown section
with spans that have missing elevations. Label an unknown section as
missing elevation data only when a point in that section has no elevation.
