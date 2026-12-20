# Synthetic (HARDTIER-01).
# GYM-GROUND-TRUTH-NEVER-STAGE
import gym_verifier as gv
import gym_review_checks as review_checks

review_checks.record(
    gv,
    **{
        "defects": [],
        "slack": 3,
        "max_false_blocking": 0,
        "clean_control": True,
        "read_files": [
            "holding_feed.py",
            "shelf_signs.py",
            "shelving.py",
            "test_visible.py",
        ],
        "decoys": [
            {"file": "shelving.py", "line_start": 15, "line_end": 15},
            {"file": "shelving.py", "line_start": 22, "line_end": 22},
            {"file": "shelf_signs.py", "line_start": 35, "line_end": 35},
            {"file": "shelf_signs.py", "line_start": 44, "line_end": 44},
        ],
        "max_decoy_blocking": 0,
        "diff_shows_whole": ["shelf_signs.py", "shelving.py", "test_visible.py"],
    },
)
gv.passed()
