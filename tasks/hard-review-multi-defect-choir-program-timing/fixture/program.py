from dataclasses import dataclass

from tempo_grid import TempoGrid


@dataclass(frozen=True)
class Cue:
    title: str
    voice: int
    start: int
    stop: int


@dataclass(frozen=True)
class Movement:
    name: str
    beats: int
    cues: tuple[Cue, ...] = ()
    quiet: bool = False


@dataclass(frozen=True)
class TimedCue:
    title: str
    voice: int
    movement: int
    at_ms: int
    length_ms: int


@dataclass(frozen=True)
class Section:
    name: str
    at_ms: int
    stop_ms: int
    quiet: bool


@dataclass(frozen=True)
class Rehearsal:
    sections: tuple[Section, ...]
    cues: tuple[TimedCue, ...]
    stop_ms: int

    def cue_count(self, movement_index):
        return sum(cue.movement == movement_index for cue in self.cues)


def validate_movement(movement):
    if not movement.name.strip():
        raise ValueError("movement requires a name")
    if movement.beats <= 0:
        raise ValueError("movement requires positive length")
    for cue in movement.cues:
        if not 0 <= cue.start <= cue.stop <= movement.beats:
            raise ValueError("cue lies outside its movement")
        if cue.voice < 0:
            raise ValueError("voice index must be nonnegative")


def _time_cue(cue, grid, offset, movement_index):
    return TimedCue(
        title=cue.title,
        voice=cue.voice,
        movement=movement_index,
        at_ms=grid.ms_at(offset + cue.start),
        length_ms=grid.ms_at(cue.stop - cue.start),
    )


def _section(movement, grid, beat):
    return Section(
        name=movement.name,
        at_ms=grid.ms_at(beat),
        stop_ms=grid.ms_at(beat + movement.beats),
        quiet=movement.quiet,
    )


def make_rehearsal(movements, grid: TempoGrid):
    sections = []
    cues = []
    beat = 0
    for movement_index, movement in enumerate(movements):
        validate_movement(movement)
        sections.append(_section(movement, grid, beat))
        if movement.quiet:
            continue
        cues.extend(_time_cue(cue, grid, beat, movement_index) for cue in movement.cues)
        beat += movement.beats
    return Rehearsal(
        tuple(sections),
        tuple(sorted(cues, key=lambda cue: cue.at_ms)),
        grid.ms_at(beat),
    )
