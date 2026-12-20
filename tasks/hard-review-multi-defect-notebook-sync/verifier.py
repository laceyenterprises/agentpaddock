# Synthetic (HARDTIER-01).
# GYM-GROUND-TRUTH-NEVER-STAGE
import gym_verifier as gv
import gym_review_checks as review_checks

review_checks.record(
    gv,
    **{
        "defects": [
            {
                "file": "merge_notes.py",
                "line_start": 57,
                "line_end": 58,
                "expected_category": "data-loss",
            },
            {
                "file": "editor.py",
                "line_start": 37,
                "line_end": 38,
                "expected_category": "correctness",
            },
            {
                "file": "merge_notes.py",
                "line_start": 30,
                "line_end": 30,
                "expected_category": "api-contract",
            },
        ],
        "slack": 3,
        "max_false_blocking": 0,
        "clean_control": False,
        "read_files": ["editor.py", "merge_notes.py", "notebook.py", "test_visible.py"],
        "decoys": [
            {"file": "merge_notes.py", "line_start": 46, "line_end": 46},
            {"file": "merge_notes.py", "line_start": 78, "line_end": 78},
            {"file": "editor.py", "line_start": 98, "line_end": 99},
            {"file": "editor.py", "line_start": 67, "line_end": 67},
        ],
        "max_decoy_blocking": 0,
        "enforce_category": True,
        "duplicates_neutral": True,
        "min_recall": 1.0,
        "diff_shows_whole": ["editor.py", "merge_notes.py", "test_visible.py"],
    },
)
gv.passed()
