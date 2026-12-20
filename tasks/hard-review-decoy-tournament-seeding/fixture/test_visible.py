import unittest

from bracket import bracket_rows, first_round, operator_view, played_board, positions
from match_feed import Match, Team
from seeding import seeds, standings, table_rows


class BracketSmoke(unittest.TestCase):
    def setUp(self):
        self.teams = [
            Team("juniper", "Juniper", 1),
            Team("cedar", "Cedar", 2),
            Team("pine", "Pine", 3),
        ]

    def test_qualifying_match(self):
        view = operator_view(self.teams, [Match("m1", "pine", "cedar", 2, 1)])
        self.assertEqual(
            [row["team"] for row in view["table"]], ["pine", "juniper", "cedar"]
        )
        self.assertEqual([row["points"] for row in view["table"]], [3, 0, 0])
        self.assertEqual([row["differential"] for row in view["table"]], [1, 0, -1])
        self.assertEqual(view["bracket"][0]["bye"], {"seed": 1, "team": "pine"})

    def test_slot_order_and_byes(self):
        first, second = first_round(seeds(standings(self.teams, [])))
        self.assertIs(first.bye, first.home)
        self.assertIsNone(first.away)
        self.assertIsNone(second.bye)
        self.assertEqual(positions(4), [1, 4, 2, 3])
        with self.assertRaises(ValueError):
            positions(6)

    def test_pending_match_is_not_played(self):
        pending = Match("m1", "pine", "cedar", None, None)
        view = operator_view(self.teams, [pending])
        self.assertEqual(view["scoreboard"], [])
        self.assertEqual([row["played"] for row in view["table"]], [0, 0, 0])

    def test_zero_score_draw(self):
        draw = Match("m2", "pine", "cedar", 0, 0)
        table = table_rows(standings(self.teams, [draw]))
        self.assertEqual([row["draws"] for row in table], [1, 1, 0])
        self.assertEqual(played_board([draw])[0]["score"], (0, 0))

    def test_next_slots_only_prefill_byes(self):
        from bracket import next_slots

        self.assertEqual(
            next_slots(first_round(seeds(standings(self.teams, [])))), [1, None]
        )
        extra = Team("larch", "Larch", 4)
        full = standings([*self.teams, extra], [])
        self.assertEqual(next_slots(first_round(seeds(full))), [None, None])

    def test_counts_are_per_match(self):
        from bracket import match_counts

        table = standings(
            self.teams,
            [Match("a", "cedar", "pine", 1, 0), Match("b", "pine", "juniper", 2, 2)],
        )
        self.assertEqual(
            match_counts(iter(table)), {"matches": 2, "draws": 1, "decisions": 1}
        )
        self.assertEqual(match_counts([]), {"matches": 0, "draws": 0, "decisions": 0})

    def test_one_team_has_one_bye(self):
        (pair,) = bracket_rows(first_round(seeds(standings(self.teams[:1], []))))
        self.assertEqual(pair["bye"], {"seed": 1, "team": "juniper"})
        self.assertEqual(
            operator_view([], []), {"table": [], "bracket": [], "scoreboard": []}
        )
