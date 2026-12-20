from dataclasses import dataclass


@dataclass(frozen=True)
class Team:
    code: str
    name: str
    registered: int


@dataclass(frozen=True)
class Match:
    """One feed row, whose scores are already confirmed when present.

    Scores are either both nonnegative integers or both None (pending).
    Exhibitions have ordinary confirmed scores for the operator board
    but never contribute to qualifying totals. Every non-exhibition
    confirmed row is a qualifying result. The caller supplies distinct
    match IDs and registered teams with distinct registration ordinals.
    """

    identifier: str
    home: str
    away: str
    home_score: int | None
    away_score: int | None
    exhibition: bool = False

    @property
    def played(self):
        return self.home_score is not None and self.away_score is not None
