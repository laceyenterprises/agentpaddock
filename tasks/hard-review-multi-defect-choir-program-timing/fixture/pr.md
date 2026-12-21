# Choir program timing

Add a rehearsal schedule and generate the cue desk feed and program card.
Each movement has positive length in beats. Cue beats are local to their
movement and must lie within its bounds. Movement offsets accumulate from
the beginning of the program. Use the existing tempo grid for timestamps
on the whole program and the existing feed format for the desk. The caller
supplies a tempo grid whose ascending change beats start at zero.

Movements marked quiet still reserve rehearsal time. Their voices do not
produce desk cues. Other movements reserve time even when they have no
cues. The rehearsal editor supplies cue starts and stops as whole beats.
For cue beats, validation here checks only order and movement bounds.
The stop can equal the end of a movement. Several cues can start together.
At the same timestamp, keep their author order rather than sorting by voice
or title. A zero-beat cue is an intentional pulse at a single timestamp.

The printed card uses seconds, showing a decimal digit when needed, and
displays one-based human movement numbers. The desk feed always includes
a program-end marker, even if there were no cues. Valid voice indices
start at zero in the rehearsal editor.
