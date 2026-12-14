import gym_verifier as gv
from gym_doc_checks import verify_captured_document

DISABLING_CLAIM = r"disabl\w*|(?:no|without)\s+cach\w*"

CONTRACT = {
    "required_facts": {
        "entries": {
            "statement": "The default for cache.max_entries is 128.",
            "patterns": [
                "cache\\.max_entries\\b",
                "(?<![\\w.+-])128\\b(?!\\.\\d)",
                "\\bdefaults?\\b|[=:|]",
            ],
            "scope": "unit",
            "reject": ["\\bdefaults?\\s*(?:is|to|:|=)?\\s*[ `\"\\']*(?!128\\b)\\d+"],
            "default_column": True,
        },
        "ttl": {
            "statement": "The default for cache.ttl_seconds is 60 seconds.",
            "patterns": [
                "cache\\.ttl_seconds\\b",
                "(?<![\\w.+-])60\\b(?!\\.\\d)",
                "\\bdefaults?\\b|[=:|]",
            ],
            "scope": "unit",
            "reject": ["\\bdefaults?\\s*(?:is|to|:|=)?\\s*[ `\"\\']*(?!60\\b)\\d+"],
            "default_column": True,
        },
        "disabled": {
            "statement": "Setting cache.ttl_seconds to zero disables caching.",
            "patterns": [
                "(?:cache\\.)?ttl_seconds\\b",
                "(?<![\\w.+-])0\\b(?!\\.\\d)",
                DISABLING_CLAIM,
            ],
            "scope": "unit",
            "reject": [
                "ttl_seconds\\b[ `\"\\']*\\s*(?:=|:|to|is)\\s*[ `\"\\']*(?!0\\b)\\d+"
            ],
            "reject_unit_requires": [DISABLING_CLAIM],
        },
        "invalid": {
            "statement": "A negative TTL is invalid and causes the command to exit with status 2.",
            "patterns": ["\\bnegative\\b", "(?<![\\w.+-])2\\b(?!\\.\\d)"],
            "scope": "unit",
            "reject": [
                "\\b(?:returns?|exits?)(?:\\s+(?:with|exit|code|status)){0,3}\\s*[ "
                "`\"\\']*(?!2\\b)\\d+\\b"
            ],
        },
        "eviction": {
            "statement": "The cache evicts the least recently used entry first.",
            "patterns": [
                "evict\\w*|replacement",
                "least[ -]recently[ -]used|\\bLRU\\b",
            ],
            "scope": "unit",
        },
        "bypass": {
            "statement": "The --no-cache flag bypasses both cache reads and cache writes.",
            "patterns": [
                "--no-cache\\b",
                "bypass\\w*|skip\\w*|disabl\\w*",
                "\\bread\\w*",
                r"\bwrite\w*|\bwriting(?: to (?:it|(?:the )?cache))? "
                r"(?:is|are) (?:bypassed|skipped|disabled)\b"
                r"|\b(?:bypass|skip|disabl)\w* (?:both )?reading(?: from (?:the )?cache)? and writing\b",
            ],
            "scope": "unit",
        },
    },
    "forbidden_claims": {
        "old": ["defaults to 256", "defaults to 300", "Eviction is FIFO"]
    },
    "known_flags": ["--no-cache"],
    "known_config_keys": ["cache.max_entries", "cache.ttl_seconds"],
    "preserved_headings": ["## Cache"],
}

verify_captured_document(gv, "guide.md", **CONTRACT)
