# Synthetic (HARDTIER-02).
# GYM-GROUND-TRUTH-NEVER-STAGE
import gym_verifier as gv
import gym_review_checks as review_checks

review_checks.record(
    gv,
    **{
        "defects": [
            {
                "file": "program.py",
                "line_start": 87,
                "line_end": 88,
                "expected_category": "correctness",
            },
            {
                "file": "program.py",
                "line_start": 67,
                "line_end": 67,
                "expected_category": "api-contract",
            },
            {
                "file": "rehearsal_output.py",
                "line_start": 7,
                "line_end": 7,
                "expected_category": "correctness",
            },
        ],
        "slack": 2,
        "max_false_blocking": 0,
        "clean_control": False,
        "read_files": [
            "desk_feed.py",
            "program.py",
            "rehearsal_output.py",
            "tempo_grid.py",
            "test_visible.py",
        ],
        "decoys": [
            {"file": "program.py", "line_start": 55, "line_end": 55},
            {"file": "program.py", "line_start": 93, "line_end": 93},
            {"file": "rehearsal_output.py", "line_start": 12, "line_end": 12},
            {"file": "rehearsal_output.py", "line_start": 41, "line_end": 41},
        ],
        "max_decoy_blocking": 0,
        "duplicates_neutral": True,
        "min_recall": 1.0,
        "diff_shows_whole": ["program.py", "rehearsal_output.py", "test_visible.py"],
    },
)
gv.passed()
