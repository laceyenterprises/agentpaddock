from program import Cue, Movement, make_rehearsal
from rehearsal_output import desk_messages
from tempo_grid import TempoGrid


def test_quiet_movement_drops_from_the_timeline():
    grid = TempoGrid(((0, 500),))
    quiet = Movement("Silent introduction", 4, quiet=True)
    following = Movement("Entry", 3, (Cue("Sing", 1, 0, 1),))
    plan = make_rehearsal([quiet, following], grid)
    assert plan.sections[0].stop_ms == 2000
    assert plan.cues[0].at_ms == 0
    assert plan.stop_ms == 1500


def test_duration_uses_tempo_from_program_start():
    grid = TempoGrid(((0, 500), (4, 750)))
    lead = Movement("Lead", 4)
    following = Movement("Entry", 3, (Cue("Hold", 1, 0, 2),))
    cue = make_rehearsal([lead, following], grid).cues[0]
    assert cue.at_ms == 2000 and cue.length_ms == 1000
    assert grid.ms_at(6) - grid.ms_at(4) == 1500


def test_editor_voice_zero_becomes_broadcast():
    grid = TempoGrid(((0, 500),))
    plan = make_rehearsal([Movement("Entry", 4, (Cue("Solo", 0, 0, 1),))], grid)
    assert next(desk_messages(plan)).voice == 0
