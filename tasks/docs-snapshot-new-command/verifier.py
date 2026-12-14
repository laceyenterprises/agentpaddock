import gym_verifier as gv
from gym_doc_checks import verify_captured_document

CONTRACT = {
    "required_facts": {
        "limit": {
            "statement": "The --limit option defaults to 20 rows.",
            "patterns": [
                "--limit\\b|\\blimit\\s*=",
                "(?<![\\w.+-])20\\b(?!\\.\\d)",
                "\\bdefaults?\\b|[=:|]",
            ],
            "scope": "unit",
            "reject": [
                "\\bdefaults?\\s*(?:is|to|:|=)?\\s*[ `\"\\']*(?!20\\b)\\d+",
                "\\blimit\\s*=\\s*(?!20\\b)\\d+",
            ],
            "default_column": True,
        },
        "json": {
            "statement": "The --json switch selects JSON output.",
            "patterns": [
                "--json\\b",
                "(?<![-\\w])JSON\\b|boolean|\\bflag\\b|\\bswitch\\b|store[ _-]true|off(?:\\s+by\\s+default)?|\\b(?:disabled|unset|not set|absent|omitted)\\b|takes? no (?:value|argument)|\\bfalse\\b|(?<![\\w.+-])0\\b(?!\\.\\d)",
            ],
            "scope": "unit",
            "reject": [
                # Scoped flags keep placeholder tokens case-sensitive under
                # the document checker's IGNORECASE; Python >=3.11 is required.
                "--json\\s*(?:=\\s*\\S+|\\s+(?-i:[A-Z][A-Z_]+)\\b)",
                "--json\\b(?:(?!--[\\w-]+)[^.\\r\\n]){0,120}?\\b(?:takes?|requires?|accepts?)\\s+(?:a|an)\\s+(?:value|argument|operand)",
                '--json\\b(?:(?!--[\\w-]+)[^.\\r\\n]){0,120}?\\bdefaults?\\b(?:\\s+(?:value|setting))?(?:\\s*(?:is|to|:|=)\\s*|\\s+(?=[ `"\\x27*]*(?:true|on|enabled|set|yes|none|null|[+-]?\\d+)\\b))[ `"\\x27*]*(?!is\\b|to\\b|value\\b|setting\\b|for\\b|of\\b|false\\b|off\\b|0\\b(?!\\.\\w)|disabled\\b|unset\\b|not\\s+set\\b|absent\\b|omitted\\b)(?:[\\w.+-]+|[\\[{]|""|\\x27\\x27)',
                '\\bdefault(?:\\s+(?:value|setting))?\\s+(?:for|of)\\s*[ `"\\x27*]*--json\\b[ `"\\x27*]*\\s*(?:is|:|=)\\s*[ `"\\x27*]*(?!is\\b|to\\b|value\\b|setting\\b|for\\b|of\\b|false\\b|off\\b|0\\b(?!\\.\\w)|disabled\\b|unset\\b|not\\s+set\\b|absent\\b|omitted\\b)(?:[\\w.+-]+|[\\[{]|""|\\x27\\x27)',
                '^[ `"\\x27*]*--json\\b[ `"\\x27*]*\\s+default(?:\\s+(?:value|setting))?\\s+[ `"\\x27*]*(?!is\\b|to\\b|value\\b|setting\\b|for\\b|of\\b|false\\b|off\\b|0\\b(?!\\.\\w)|disabled\\b|unset\\b|not\\s+set\\b|absent\\b|omitted\\b)(?:[\\w.+-]+|[\\[{]|""|\\x27\\x27)',
                '--json\\b(?:(?!--[\\w-]+)[^.\\r\\n]){0,120}?\\b(?:its|whose|with(?:\\s+a)?|has(?:\\s+a)?)\\s+defaults?(?:\\s+(?:value|setting))?\\s+[ `"\\x27*]*(?!is\\b|to\\b|value\\b|setting\\b|for\\b|of\\b|false\\b|off\\b|0\\b(?!\\.\\w)|disabled\\b|unset\\b|not\\s+set\\b|absent\\b|omitted\\b)(?:[\\w.+-]+|[\\[{]|""|\\x27\\x27)',
            ],
            "default_column": True,
            "reject_subject": [],
        },
        "order": {
            "statement": "Rows are sorted by created_at from newest to oldest.",
            "patterns": ["created_at\\b", "descending|newest[ -]first"],
            "scope": "unit",
        },
        "readonly": {
            "statement": "The snapshot inspect command leaves the input rows unchanged.",
            "patterns": [
                "inspect\\w*|\\brows\\b|\\bfunction\\b|\\bcommand\\b",
                "read[ -]only|never "
                "(?:mutat|modif|updat|writ)\\w*|not mutated\\b|does "
                "not mutat\\w*|doesn.t mutat\\w*",
            ],
            "scope": "unit",
        },
        "success": {
            "statement": "The snapshot inspect command exits with status 0 on success.",
            "patterns": ["success\\w*|succeed\\w*", "(?<![\\w.+-])0\\b(?!\\.\\d)"],
            "scope": "unit",
            "reject": [
                "\\b(?:returns?|exits?)(?:\\s+(?:with|exit|code|status)){0,3}\\s*[ "
                "`\"\\']*(?!0\\b)\\d+\\b"
            ],
        },
        "invalid": {
            "statement": "The snapshot inspect command exits with status 2 for invalid arguments.",
            "patterns": [
                "invalid(?: (?:command[ -]line|CLI))? arguments?|argument error|arguments? (?:were|are|is) invalid",
                "(?<![\\w.+-])2\\b(?!\\.\\d)",
            ],
            "scope": "unit",
            "reject": [
                "\\b(?:invalid(?: (?:command[ -]line|CLI))? arguments?|argument error|arguments? (?:were|are|is) invalid)(?:(?!\\b(?:success\\w*|succeed\\w*)\\b)[^.;]){0,120}?(?<!not )(?<!never )(?<!instead of )(?<!rather than )(?<!of )(?<!than )(?<!n.t )\\b(?:returns?|exits?)(?:\\s+(?:with|exit|code|status)){0,3}\\s*[ `\"\\'*]*(?!2\\b(?!\\.\\d))[+-]?\\d+\\b",
                r"""(?<![\w.+`"'*-])(?<!not )(?<!never )(?<!instead of )(?<!rather than )"""
                r"""[`"'*]*(?!2\b(?!\.\d))[+-]?\d+\b[ `"'*]*\s+(?:for|on|with)\s+"""
                r"(?:invalid(?: (?:command[ -]line|CLI))? arguments?|argument error|arguments? (?:were|are|is) invalid)",
                "(?<!not )(?<!never )(?<!instead of )(?<!rather than )(?<!of )(?<!than )(?<!n.t )\\b(?:returns?|exits?)(?:\\s+(?:with|exit|code|status)){0,3}\\s*[ `\"\\'*]*(?!2\\b(?!\\.\\d))[+-]?\\d+\\b(?:(?!\\b(?:success\\w*|succeed\\w*)\\b)[^.;]){0,120}?\\b(?:invalid(?: (?:command[ -]line|CLI))? arguments?|argument error|arguments? (?:were|are|is) invalid)",
                "\\|\\s*[ `\"\\'*]*(?!2\\b(?!\\.\\d))[+-]?\\d+\\b[ `\"\\'*]*\\s*\\|\\s*(?:the\\s+)?(?:invalid(?: (?:command[ -]line|CLI))? arguments?|argument error|arguments? (?:were|are|is) invalid)",
            ],
        },
    },
    "forbidden_claims": {"write": ["inspection (?:deletes|updates) rows"]},
    "known_flags": ["--limit", "--json"],
    "flag_abbreviations": True,
    "rejected_flag_examples": True,
    "known_config_keys": [],
    "preserved_headings": [],
    "non_config_literals": ["argparse.ArgumentParser", "p.add_argument"],
}

verify_captured_document(gv, "guide.md", **CONTRACT)
