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
            "elevation.py",
            "route_profile.py",
            "test_visible.py",
            "trace_feed.py",
        ],
        "decoys": [
            {"file": "elevation.py", "line_start": 49, "line_end": 50},
            {"file": "elevation.py", "line_start": 65, "line_end": 65},
            {"file": "elevation.py", "line_start": 39, "line_end": 39},
            {"file": "route_profile.py", "line_start": 28, "line_end": 29},
        ],
        "max_decoy_blocking": 0,
        "diff_shows_whole": ["elevation.py", "route_profile.py", "test_visible.py"],
    },
)
gv.passed()
