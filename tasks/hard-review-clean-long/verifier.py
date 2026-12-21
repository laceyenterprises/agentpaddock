# Source PR/review: synthetic hard-review clean control for HRF-04 (see expected/PROVENANCE.md).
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
            "alerts.py",
            "digest.py",
            "notify.py",
            "notifyctl.py",
            "quiet_hours.py",
        ],
        "diff_shows_whole": [
            "alerts.py",
            "digest.py",
            "notify.py",
            "notifyctl.py",
            "quiet_hours.py",
        ],
        "decoys": [
            {"file": "notify.py", "line_start": 92, "line_end": 95},
            {"file": "notify.py", "line_start": 88, "line_end": 91},
            {"file": "notify.py", "line_start": 29, "line_end": 35},
            {"file": "quiet_hours.py", "line_start": 59, "line_end": 61},
            {"file": "digest.py", "line_start": 54, "line_end": 54},
            {"file": "digest.py", "line_start": 81, "line_end": 84},
            {"file": "digest.py", "line_start": 108, "line_end": 110},
        ],
        "max_decoy_blocking": 0,
    },
)
gv.passed()
