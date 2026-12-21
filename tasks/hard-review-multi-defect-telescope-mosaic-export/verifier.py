# Synthetic (HARDTIER-02).
# GYM-GROUND-TRUTH-NEVER-STAGE
import gym_verifier as gv
import gym_review_checks as review_checks

review_checks.record(
    gv,
    **{
        "defects": [
            {
                "file": "mosaic.py",
                "line_start": 64,
                "line_end": 66,
                "expected_category": "data-loss",
            },
            {
                "file": "mosaic.py",
                "line_start": 77,
                "line_end": 77,
                "expected_category": "correctness",
            },
            {
                "file": "preview_index.py",
                "line_start": 8,
                "line_end": 8,
                "expected_category": "api-contract",
            },
        ],
        "slack": 2,
        "max_false_blocking": 0,
        "clean_control": False,
        "read_files": [
            "catalog_record.py",
            "mosaic.py",
            "preview_index.py",
            "survey_plate.py",
            "test_visible.py",
        ],
        "decoys": [
            {"file": "mosaic.py", "line_start": 31, "line_end": 31},
            {"file": "mosaic.py", "line_start": 86, "line_end": 86},
            {"file": "preview_index.py", "line_start": 15, "line_end": 15},
            {"file": "preview_index.py", "line_start": 39, "line_end": 39},
        ],
        "max_decoy_blocking": 0,
        "duplicates_neutral": True,
        "min_recall": 1.0,
        "diff_shows_whole": ["mosaic.py", "preview_index.py", "test_visible.py"],
    },
)
gv.passed()
