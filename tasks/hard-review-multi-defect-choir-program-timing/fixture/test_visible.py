import unittest

from desk_feed import End
from program import Cue, Movement, make_rehearsal
from rehearsal_output import desk_messages, program_card, timing_rows
from tempo_grid import TempoGrid


GRID = TempoGrid(((0, 500),))


class ProgramTests(unittest.TestCase):
    def test_constant_tempo(self):
        cue = Cue("Entry", 1, 1, 4)
        plan = make_rehearsal([Movement("Warmup", 4, (cue,))], GRID)
        timed = plan.cues[0]
        self.assertEqual((timed.at_ms, timed.length_ms), (500, 1500))
        self.assertEqual(plan.stop_ms, 2000)

    def test_silent_movement_with_no_cues_still_has_length(self):
        plan = make_rehearsal([Movement("Setup", 3), Movement("Warmup", 4)], GRID)
        self.assertEqual([section.at_ms for section in plan.sections], [0, 1500])
        self.assertEqual(plan.stop_ms, 3500)

    def test_same_time_keeps_author_order(self):
        cues = (Cue("Last voice", 2, 0, 1), Cue("First voice", 0, 0, 1))
        plan = make_rehearsal([Movement("Warmup", 2, cues)], GRID)
        self.assertEqual(
            [cue.title for cue in plan.cues], ["Last voice", "First voice"]
        )

    def test_zero_length_cue_survives(self):
        cue = Cue("Tap", 0, 2, 2)
        plan = make_rehearsal([Movement("Warmup", 4, (cue,))], GRID)
        self.assertEqual(plan.cue_count(0), 1)
        self.assertEqual(plan.cues[0].length_ms, 0)

    def test_invalid_cue_interval_is_rejected(self):
        cue = Cue("Late", 1, 4, 5)
        with self.assertRaises(ValueError):
            make_rehearsal([Movement("Warmup", 4, (cue,))], GRID)

    def test_movement_requires_a_name_and_positive_length(self):
        for movement in (Movement("", 1), Movement("Never", 0)):
            with self.subTest(movement=movement), self.assertRaises(ValueError):
                make_rehearsal([movement], GRID)


class OutputTests(unittest.TestCase):
    def test_program_card_combines_section_and_voice_titles(self):
        cue = Cue("Entry", 0, 1, 2)
        rehearsal = make_rehearsal([Movement("Opening", 3, (cue,))], GRID)
        text = program_card(rehearsal, {0: "Ridge"})
        self.assertIn("1. Opening [0s–1.5s] (1 cues)", text)
        self.assertIn("+0.5s Ridge: Entry", text)

    def test_unnamed_voice_uses_its_display_number(self):
        cue = Cue("Echo", 1, 0, 1)
        rehearsal = make_rehearsal([Movement("Opening", 2, (cue,))], GRID)
        self.assertIn("voice 2: Echo", program_card(rehearsal, {}))

    def test_timing_rows_are_in_movement_order(self):
        program = [Movement("Intro", 2), Movement("Coda", 1)]
        self.assertEqual(
            timing_rows(make_rehearsal(program, GRID)),
            [("Intro", "0s", "1s"), ("Coda", "1s", "1.5s")],
        )

    def test_empty_cue_feed_keeps_end_marker(self):
        rehearsal = make_rehearsal([Movement("Setup", 4)], GRID)
        self.assertEqual(list(desk_messages(rehearsal)), [End(at_ms=2000)])

    def test_end_marker_follows_the_last_cue(self):
        rehearsal = make_rehearsal(
            [Movement("Opening", 4, (Cue("Entry", 0, 0, 1),))], GRID
        )
        first, last = desk_messages(rehearsal)
        self.assertEqual(first.caption, "Entry")
        self.assertEqual(last, End(at_ms=2000))

    def test_card_numbers_sections_even_when_one_has_no_cues(self):
        rehearsal = make_rehearsal([Movement("Setup", 2), Movement("Opening", 4)], GRID)
        self.assertIn("2. Opening", program_card(rehearsal, {}))

    def test_card_shows_cue_offset_from_its_section_start(self):
        plan = [Movement("Setup", 2), Movement("Opening", 4, (Cue("Entry", 0, 1, 2),))]
        self.assertIn(
            "+0.5s Ridge: Entry", program_card(make_rehearsal(plan, GRID), {0: "Ridge"})
        )

    def test_negative_voice_is_invalid(self):
        bad = Movement("Setup", 2, (Cue("Entry", -1, 0, 1),))
        with self.assertRaises(ValueError):
            make_rehearsal([bad], GRID)

    def test_pulse_at_movement_end_is_valid(self):
        cue = Cue("Cut", 0, 2, 2)
        rehearsal = make_rehearsal([Movement("Opening", 2, (cue,))], GRID)
        self.assertEqual(rehearsal.cues[0].at_ms, rehearsal.stop_ms)
        self.assertEqual(rehearsal.cues[0].length_ms, 0)

    def test_empty_program_has_zero_end_time(self):
        self.assertEqual(list(desk_messages(make_rehearsal([], GRID))), [End(at_ms=0)])
