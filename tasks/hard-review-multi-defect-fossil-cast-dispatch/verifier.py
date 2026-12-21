# Synthetic (HARDTIER-02).
# GYM-GROUND-TRUTH-NEVER-STAGE
import gym_verifier as gv
import gym_review_checks as review_checks

review_checks.record(
    gv,
    **{
        "defects": [
            {
                "file": "packing.py",
                "line_start": 64,
                "line_end": 64,
                "expected_category": "correctness",
            },
            {
                "any_of": [
                    {"file": "packing.py", "line_start": 38, "line_end": 38},
                    {"file": "packing.py", "line_start": 75, "line_end": 75},
                ],
                "expected_category": "data-loss",
            },
            {
                "file": "handling.py",
                "line_start": 26,
                "line_end": 26,
                "expected_category": "api-contract",
            },
        ],
        "slack": 2,
        "max_false_blocking": 0,
        "clean_control": False,
        "read_files": [
            "cabinets.py",
            "cast_ledger.py",
            "handling.py",
            "manifest_text.py",
            "packing.py",
            "test_visible.py",
        ],
        "decoys": [
            {"file": "packing.py", "line_start": 47, "line_end": 47},
            {"file": "packing.py", "line_start": 55, "line_end": 55},
            {"file": "manifest_text.py", "line_start": 24, "line_end": 24},
            {"file": "manifest_text.py", "line_start": 10, "line_end": 10},
        ],
        "max_decoy_blocking": 0,
        "duplicates_neutral": True,
        "min_recall": 1.0,
        "diff_shows_whole": [
            "handling.py",
            "manifest_text.py",
            "packing.py",
            "test_visible.py",
        ],
    },
)
gv.passed()
