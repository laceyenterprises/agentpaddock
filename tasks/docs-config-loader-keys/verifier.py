import gym_verifier as gv
from gym_doc_checks import verify_captured_document

KEY = r"(?<![\w.-])(?:roles\.)?build_pack_default_worker_class(?![\w-]|\.[A-Za-z_])"
TABLE_SUBJECT = rf"""^\|\s*[`"'*]*{KEY}[`"'*]*\s*(?=\|)"""
DEFAULT_LABEL = (
    rf"(?:\bdefaults?\b(?:\s+(?:value|setting)\b)?(?:\s+(?:for|of)\s+[`\"']*{KEY})?"
    r"""|__default\b)[\s`"'*():=—-]*(?:(?:is|to)\b[\s`"'*():=—-]*)?"""
)
VALUE_CELL = r"""(?<!\\)\|\s*[`"'*(]*{value}[`"'*)]*\s*(?=\|)"""
DEFAULT_CLAIM = (
    rf"(?:{TABLE_SUBJECT}|^(?!\|)).*?(?:{DEFAULT_LABEL}{{value}}(?![\w-])"
    r"""|(?<![\w-]){value}[`"'*]*\s+is\s+(?:the\s+)?default\b)"""
)
ASSIGNMENT = rf"""{KEY}[`"']*\s*[=:]\s*[`"']*plan(?![\w-])"""
WRONG_DEFAULT = r"(?:none|codex|claude-code)"

CONTRACT = {
    "required_facts": {
        "values": {
            "statement": "The allowed values of roles.build_pack_default_worker_class are plan, codex, and claude-code.",
            "patterns": [
                "build_pack_default_worker_class\\b|allowed values|__enum",
                "\\bplan\\b",
                "\\bcodex\\b",
                "\\bclaude-code\\b",
            ],
            "scope": "unit",
        },
        "default": {
            "statement": "The default for roles.build_pack_default_worker_class is plan.",
            "patterns": [
                rf"\bdefaults?\b|__default|{KEY}",
                DEFAULT_CLAIM.format(value="plan")
                + f"|{ASSIGNMENT}|{TABLE_SUBJECT}.*?{VALUE_CELL.format(value='plan')}",
            ],
            "scope": "unit",
            # A wrong default claim anywhere vetoes this fact. An enum cell
            # with several values, or a cell under an options header, makes
            # no default claim. A bare value cell can claim a default when
            # the table has no explicit default column.
            "reject": [
                DEFAULT_CLAIM.format(value=WRONG_DEFAULT),
                rf"{TABLE_SUBJECT}.*?{VALUE_CELL.format(value=WRONG_DEFAULT)}",
            ],
            "default_column": True,
            "default_claims": True,
        },
    },
    "forbidden_claims": {},
    "known_flags": [],
    "known_config_keys": ["roles.build_pack_default_worker_class"],
    "preserved_headings": ["## Config keys"],
    "non_config_literals": ["roles.__keys"],
}

verify_captured_document(gv, "guide.md", **CONTRACT)
