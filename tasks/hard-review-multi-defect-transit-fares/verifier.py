# Synthetic (HARDTIER-01).
# GYM-GROUND-TRUTH-NEVER-STAGE
import gym_verifier as gv
import gym_review_checks as review_checks

review_checks.record(
    gv,
    **{
        "defects": [
            {
                "file": "fares.py",
                "line_start": 52,
                "line_end": 53,
                "expected_category": "correctness",
            },
            {
                "file": "statement.py",
                "line_start": 52,
                "line_end": 54,
                "expected_category": "data-loss",
            },
            {
                "file": "fares.py",
                "line_start": 43,
                "line_end": 43,
                "expected_category": "api-contract",
            },
        ],
        "slack": 3,
        "max_false_blocking": 0,
        "clean_control": False,
        "read_files": ["fares.py", "statement.py", "tariff.py", "test_visible.py"],
        "decoys": [
            {"file": "fares.py", "line_start": 28, "line_end": 28},
            {"file": "fares.py", "line_start": 24, "line_end": 24},
            {"file": "statement.py", "line_start": 83, "line_end": 83},
        ],
        "max_decoy_blocking": 0,
        "enforce_category": True,
        "duplicates_neutral": True,
        "min_recall": 1.0,
        "diff_shows_whole": ["fares.py", "statement.py", "test_visible.py"],
    },
)
gv.passed()
