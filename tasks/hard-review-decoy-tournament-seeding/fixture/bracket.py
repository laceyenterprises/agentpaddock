"""Create first-round pairings and operator display data."""

from dataclasses import dataclass

from seeding import Seed, seeds, standings, table_rows


def positions(size):
    """Return mirrored seed slots, with the stronger seed on top of its pair.

    size must be a power of two of at least two. Adjacent slots
    play each other and adjacent pair winners meet next.
    """
    if size < 2 or size & (size - 1):
        raise ValueError("bracket size must be a power of two")
    layout = [1, 2]
    while len(layout) < size:
        mirror = 2 * len(layout) + 1
        layout = [seed for original in layout for seed in (original, mirror - original)]
    return layout


@dataclass(frozen=True)
class Pairing:
    home: Seed | None
    away: Seed | None

    @property
    def bye(self):
        if self.home is None:
            return self.away
        if self.away is None:
            return self.home
        return None


def first_round(entries):
    if not entries:
        return ()
    size = max(2, 1 << (len(entries) - 1).bit_length())
    ordered = {entry.number: entry for entry in entries}
    slots = [ordered.get(number) for number in positions(size)]
    return tuple(Pairing(slots[index], slots[index + 1]) for index in range(0, size, 2))


def _entrant(seed):
    if seed is None:
        return None
    return {"seed": seed.number, "team": seed.team.code}


def bracket_rows(round_one):
    return [
        {
            "home": _entrant(pair.home),
            "away": _entrant(pair.away),
            "bye": _entrant(pair.bye),
        }
        for pair in round_one
    ]


def played_board(matches):
    return [
        {
            "match": row.identifier,
            "home": row.home,
            "away": row.away,
            "score": (row.home_score, row.away_score),
            "exhibition": row.exhibition,
        }
        for row in matches
        if row.played
    ]


def next_slots(round_one):
    """Describe each seed that advances automatically from a first-round bye.

    Use the first-round pairing index so later score updates cannot move a
    team to a different second-round slot. A contested match has no seed yet.
    """
    return [None if pair.bye is None else pair.bye.number for pair in round_one]


def match_counts(table):
    """Summarize total team outcomes and counted matches over the qualifying table."""
    table = tuple(table)
    return {
        "matches": sum(row.played for row in table) // 2,
        "draws": sum(row.draws for row in table) // 2,
        "decisions": sum(row.wins for row in table),
    }


def operator_view(teams, matches):
    matches = tuple(matches)
    table = standings(teams, matches)
    return {
        "table": table_rows(table),
        "bracket": bracket_rows(first_round(seeds(table))),
        "scoreboard": played_board(matches),
    }
