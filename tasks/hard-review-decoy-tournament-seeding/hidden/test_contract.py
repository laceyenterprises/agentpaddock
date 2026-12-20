from bracket import operator_view, positions
from match_feed import Match, Team


def test_exhibition_changes_official_order():
    teams = [Team("ash", "Ash", 0), Team("beech", "Beech", 1)]
    result = operator_view(teams, [Match("x", "beech", "ash", 9, 0, exhibition=True)])
    assert result["table"][0]["team"] == "beech"
    assert result["table"][0]["points"] == 3
    assert result["scoreboard"][0]["exhibition"] is True


def test_seed_order_and_goalless_draw():
    teams = [Team("beech", "Beech", 0), Team("ash", "Ash", 1)]
    result = operator_view(teams, [Match("q", "ash", "beech", 0, 0)])
    assert [(row["team"], row["points"]) for row in result["table"]] == [
        ("beech", 1),
        ("ash", 1),
    ]
    assert positions(8) == [1, 8, 4, 5, 2, 7, 3, 6]
