# Synthetic (HARDTIER-01).
# GYM-GROUND-TRUTH-NEVER-STAGE
import gym_verifier as gv
import gym_review_checks as review_checks

review_checks.record(
    gv,
    **{
        "defects": [
            {
                "file": "series.py",
                "line_start": 75,
                "line_end": 76,
                "expected_category": "correctness",
            },
            {
                "file": "calendar_book.py",
                "line_start": 10,
                "line_end": 10,
                "expected_category": "correctness",
            },
            {
                "file": "series.py",
                "line_start": 80,
                "line_end": 80,
                "expected_category": "api-contract",
            },
        ],
        "slack": 3,
        "max_false_blocking": 0,
        "clean_control": False,
        "read_files": ["calendar_book.py", "series.py", "test_visible.py", "venue.py"],
        "decoys": [
            {"file": "series.py", "line_start": 45, "line_end": 45},
            {"file": "series.py", "line_start": 57, "line_end": 57},
            {"file": "calendar_book.py", "line_start": 55, "line_end": 55},
        ],
        "max_decoy_blocking": 0,
        "enforce_category": True,
        "duplicates_neutral": True,
        "min_recall": 1.0,
        "diff_shows_whole": ["calendar_book.py", "series.py", "test_visible.py"],
    },
)
gv.passed()
