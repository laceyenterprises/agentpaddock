import gym_verifier as gv
from gym_doc_checks import verify_captured_document

CONTRACT = {
    "required_facts": {
        "levels": {
            "statement": "The --reasoning-level option accepts low, medium, high, and xhigh.",
            "patterns": [
                "--reasoning-level\\b",
                "\\blow\\b",
                "\\bmedium\\b",
                "\\bhigh\\b",
                "\\bxhigh\\b",
            ],
            "scope": "section",
        },
        "alias": {
            "statement": "The reasoning level max is an alias for xhigh.",
            "patterns": [
                "\\bmax\\b",
                "\\bxhigh\\b",
                "alias\\w*|normaliz\\w*|map\\w*|[|=→]|->",
            ],
            "scope": "unit",
        },
        "omitted": {
            "statement": "Omitting --reasoning-level preserves the existing baseline keys and slices.",
            "patterns": [
                "--reasoning-level\\b|reasoning|level",
                "omit\\w*|without|unset|not (?:set|supplied|specified)|unspecified",
                "preserv\\w*|unchanged|retain\\w*|same|keep\\w*",
                "\\bkeys?\\b|slice|identity|cohort",
            ],
            "scope": "paragraph",
        },
        "cohort": {
            "statement": "A requested reasoning level adds an @effort:<level> segment after the model and before any skill digest in the verdict key.",
            "patterns": [
                "effort:",
                "(?:model[^@]{0,20}@effort:|effort:[^.]{0,100}after\\s+(?:the\\s+)?[`\"\\']*(?:model|<?task(?:[-_ ]id)?>?@<?model>?))",
                "(?:@effort:[^@]{0,70}@(?:[<{]?skill[-_ ]digest)|(?:before|ahead "
                "of|preceding|precedes)\\s+(?:any |the )?(?:optional )?[`\"\\']*skill[-_ "
                "]digest|effort[^.]{0,60}(?:first tail segment|tail is added first))",
            ],
            "scope": "paragraph",
        },
    },
    "forbidden_claims": {
        "bad_alias": ["\\bmax\\b[ `]*(?:normalizes to|means|aliases)[ `]*high\\b"]
    },
    "known_flags": [
        "--task",
        "--results-dir",
        "--compression",
        "--model",
        "--confirm",
        "--suite",
        "--json",
        "--baseline",
        "--worker-class",
        "--locks-dir",
        "--tasks-dir",
        "--agent",
        "--attempt",
        "--taint-mode",
        "--no-compare",
        "--reasoning-level",
        "--priority",
    ],
    "flag_abbreviations": True,
    "rejected_flag_examples": True,
    "known_config_keys": ["worker_pool.tool_output_compression"],
    "preserved_headings": ["## Run"],
    "non_config_literals": [
        "VERDICT_KEY_SEPARATOR.join",
        "argparse.ArgumentParser",
        "argparse.ArgumentTypeError",
        "argparse.SUPPRESS",
        "baseline.add_subparsers",
        "baseline.py",
        "baseline_sub.add_parser",
        "cwp_dispatch.reasoning_level",
        "gym-baseline.json",
        "lock.add_subparsers",
        "lock_check.add_argument",
        "lock_sub.add_parser",
        "lock_update.add_argument",
        "parser.add_subparsers",
        "run.add_argument",
        "sub.add_parser",
        "suite_mod.SELECTABLE_SUITES",
        "tail.append",
        "update.add_argument",
    ],
}

verify_captured_document(gv, "guide.md", **CONTRACT)
