# Add the studio calendar exporter

Staff can preview a weekly series and reserve its UTC intervals on a shared
room calendar. The date window is local to the venue and excludes its end
date. Closed days and times that do not exist on a clock-change day do not
use up the session limit. For an ambiguous clock reading use its first
occurrence. Occupancy uses elapsed minutes and end-exclusive intervals.
An occupied room must reject any overlapping session. Different rooms are
independent. No persistent storage is involved in this change.
