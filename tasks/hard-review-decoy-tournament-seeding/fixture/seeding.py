"""Accumulate qualifying score data and produce ordered seeds."""

from dataclasses import dataclass

from match_feed import Team


@dataclass
class Tally:
    team: Team
    played: int = 0
    wins: int = 0
    draws: int = 0
    scored: int = 0
    conceded: int = 0

    @property
    def losses(self):
        return self.played - self.wins - self.draws

    @property
    def points(self):
        return 3 * self.wins + self.draws

    @property
    def differential(self):
        return self.scored - self.conceded

    def add(self, scored, conceded):
        self.played += 1
        self.wins += scored > conceded
        self.draws += scored == conceded
        self.scored += scored
        self.conceded += conceded


@dataclass(frozen=True)
class Seed:
    number: int
    team: Team
    points: int
    differential: int


def ranking_key(tally):
    return (-tally.points, -tally.differential, tally.team.registered)


def standings(teams, matches):
    table = {team.code: Tally(team) for team in teams}
    for row in matches:
        if not row.played:
            continue
        table[row.home].add(row.home_score, row.away_score)
        table[row.away].add(row.away_score, row.home_score)
    return sorted(table.values(), key=ranking_key)


def seeds(table):
    return tuple(
        Seed(number, row.team, row.points, row.differential)
        for number, row in enumerate(table, 1)
    )


def table_rows(table):
    return [
        {
            "team": row.team.code,
            "name": row.team.name,
            "played": row.played,
            "wins": row.wins,
            "draws": row.draws,
            "losses": row.losses,
            "scored": row.scored,
            "conceded": row.conceded,
            "points": row.points,
            "differential": row.differential,
        }
        for row in table
    ]
