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
                "line_start": 58,
                "line_end": 59,
                "expected_category": "data-loss",
            },
            {
                "file": "editor.py",
                "line_start": 38,
                "line_end": 39,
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
            {"file": "merge_notes.py", "line_start": 54, "line_end": 54},
            {"file": "editor.py", "line_start": 27, "line_end": 28},
            {"file": "editor.py", "line_start": 68, "line_end": 68},
        ],
        "max_decoy_blocking": 0,
        "enforce_category": True,
        "duplicates_neutral": True,
        "min_recall": 1.0,
        "diff_shows_whole": ["editor.py", "merge_notes.py", "test_visible.py"],
    },
)
gv.passed()
