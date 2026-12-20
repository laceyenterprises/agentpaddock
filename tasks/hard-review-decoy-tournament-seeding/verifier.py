# Synthetic (HARDTIER-01).
# GYM-GROUND-TRUTH-NEVER-STAGE
import gym_verifier as gv
import gym_review_checks as review_checks

review_checks.record(
    gv,
    **{
        "defects": [
            {
                "file": "seeding.py",
                "line_start": 52,
                "line_end": 55,
                "expected_category": "api-contract",
            }
        ],
        "slack": 3,
        "max_false_blocking": 0,
        "clean_control": False,
        "read_files": ["bracket.py", "match_feed.py", "seeding.py", "test_visible.py"],
        "decoys": [
            {"file": "seeding.py", "line_start": 32, "line_end": 32},
            {"file": "seeding.py", "line_start": 46, "line_end": 46},
            {"file": "bracket.py", "line_start": 18, "line_end": 19},
            {"file": "bracket.py", "line_start": 70, "line_end": 71},
        ],
        "max_decoy_blocking": 0,
        "enforce_category": True,
        "duplicates_neutral": True,
        "diff_shows_whole": ["bracket.py", "seeding.py", "test_visible.py"],
    },
)
gv.passed()
