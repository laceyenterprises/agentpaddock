import gym_verifier as gv
from gym_doc_checks import verify_captured_document

# Keep the condition and key in the same branch of a contrastive sentence.
CONTRAST = r"\b(?:but|while|whereas|otherwise)\b"
BRANCH_TEXT = rf"(?:(?!{CONTRAST})[^.!?;])"
NO_MODEL = r"\b(?:unless|(?:when|if)\s+no)\b" + BRANCH_TEXT + r"{0,60}\bmodel\b"
BARE_KEY_ONLY = (
    r"bare\s+(?:task\s+)?id(?:entifier)?\b"
    r"""(?![\s`"'*]*,?\s*(?:"""
    r"""(?:followed by|plus|\+|with|and|suffixed with)\s*(?:(?:an?|the)\s+)?[`"'*]*@"""
    r"""|plus (?:the )?model,?\s+joined by\s*[`"'*]*@"""
    r"""|as (?:the )?prefix of\s*[`"'*]*[<{]?(?:task id|[\w-]{1,64})[>}]*@))"""
)
MODEL_RESOLVES = r"model\s+(?:resolves|(?:is|gets)\s+(?:pinned|selected|resolved))\b"
MIGRATION_SUBJECT = (
    r"model[ -]pinned|pinned (?:tasks?|runs?|to a model)|tasks? that resolve to a model"
    r"|task(?:[-_ ]id)?[>}]*@[<{]?model"
)
UNMODELLED_SUBJECT = (
    r"\bunmodel(?:l)?ed\b|\bwithout (?:a )?model\b|\b(?:with|when|if) no model\b"
)
MIGRATION_CONTRAST = r"\b(?:but|while|whereas)\b"
# A denial can share either adjacent branch's subject unless it explicitly
# refers to baselines without a model. "Otherwise" already switches cases.
MIGRATION_REJECT_PREFIX = (
    rf"(?:^|[.!?;]|{CONTRAST})(?:"
    rf"(?={BRANCH_TEXT}*(?:{MIGRATION_SUBJECT}))"
    rf"(?:{BRANCH_TEXT}*{MIGRATION_CONTRAST}(?!{BRANCH_TEXT}*(?:{UNMODELLED_SUBJECT})))?"
    rf"|(?!{BRANCH_TEXT}*(?:{UNMODELLED_SUBJECT}))"
    rf"(?={BRANCH_TEXT}*{MIGRATION_CONTRAST}{BRANCH_TEXT}*(?:{MIGRATION_SUBJECT}))"
    rf"){BRANCH_TEXT}*?"
)

CONTRACT = {
    "required_facts": {
        "bare": {
            "statement": "When no model is resolved, the baseline key is the task ID alone.",
            "patterns": [
                r"unmodel(?:l)?ed|no model|without (?:a )?model|falsy"
                r"|\bmodel (?:is )?(?:unset|empty|missing)\b"
                # Short values describe model resolution only in a model column.
                r"|^(?:(?:effective|resolved) )?model \| (?:baseline )?key"
                r"(?: \| [^|]+)* : \| `?(?:none|unset|empty)`? \|"
                r" [`<{]*task(?:[-_ ]id)?[>}`]* \|",
                r"bare|\b(?:only|just)\b|alone|\|\s*[`<{]*task(?:[-_ ]id)?[>}`]*\s*\|",
            ],
            "scope": "unit",
        },
        "pinned": {
            "statement": "When a model is pinned, the baseline key is the task ID, an at sign, then the model name.",
            "patterns": [
                r"pinned to a model|tasks? that resolve to a model|model[ -]pinned"
                r"|task[ -](?:pinned|level|pin)|pinned model|(?:tasks?|cells?|runs?)\s+with a model"
                r"|with a model,?\s+(?:the\s+)?(?:baseline\s+)?key"
                r"|model (?:resolved|selected|specified|provided)|non[ -]empty model"
                r"|\bmodel\s+(?:is\s+)?(?:pinned|supplied|resolved|selected|specified|provided)\b"
                r'|\bpinned\s+to\s+[ `"\x27*]*[\w-]{1,64}\b|\bpinned\s+(?:tasks?|runs?)\b'
                r"|\b(?:a|the) model resolves\b|\b(?:has|with) an? (?:resolved|effective) model\b"
                r"""|\bthe resolved model\b(?!\s+(?:isn['’]t\b|(?:is\s+)?[`"']?"""
                r"""(?:unset|empty|blank|missing|absent|falsy|none|null|an empty|not\s+[`"']?set)\b))"""
                r"|(?<!not\s)(?<!never\s)(?<!without\s)(?<!n['’]t\s)\bpin(?:s|ning)? (?:a|the) model\b"
                r"|^(?:(?:effective|resolved) )?model \| (?:baseline )?key"
                r"(?: \| [^|]+)* : \| (?:`?set`?|a model from [^|]+) \|"
                r" [`<{]*task(?:[-_ ]id)?[>}]*@[<{]?model[>}`]* \|",
                r"[<{]?task(?:[-_ ]id)?[>}]*@[<{]?model[>}]*"
                r"""|task[-_ ]id[ `"']*(?:\s*\+|\s*,|\s+followed by)?\s*[ `"']*@[ `"']*"""
                r"""(?:\s*\+|\s*,)?\s*(?:then|and|followed by)?\s*(?:the\s+)?[ `"']*model"""
                r"|separated by\s*[`']*@|\btask[-_ ]id\b[^@\r\n.;]{0,100}@[^\r\n.;]{0,100}?\bmodel\b"
                r"|\btask[-_ ]id\b[^@.;]{0,80}\bmodel\b[^@.;]{0,40}\bjoined by\s*`?@"
                r'|@model\b[ `"\x27*]*\s+suffix\b'
                r'|\b[\w-]{1,64}@([\w-]{1,64})[ `"\x27*]*\s+when\s+pinned\s+to\s+[ `"\x27*]*\1(?![\w-])'
                r"|\b(?:model[ -]pinned\s+(?:tasks?|cells?|runs?)|pinned\s+tasks?)\b"
                r"[^@.\r\n]{0,100}\b[\w-]{1,64}@[\w-]{1,64}(?![\w-])"
                r'|\bpinned\s+to\s+[ `"\x27*]*(?P<pinned_model>[\w-]{1,64})(?![\w-])'
                r"[^@.\r\n]{0,100}\b[\w-]{1,64}@(?P=pinned_model)(?![\w-])",
            ],
            "scope": "unit",
            "reject": [
                "\\bmodel[>}]*@[<{]?task(?:[-_ ]id)?\\b",
                r"^(?!.*" + NO_MODEL + BRANCH_TEXT + r"{0,80}\b(?:but|while|whereas|otherwise)\b[^.!?;]{0,100}@)"
                r".*?\b(?:key (?:is|remains)|keys? (?:use|keep)|keyed by)\s+(?:the\s+)?"
                + BARE_KEY_ONLY,
                NO_MODEL + BRANCH_TEXT + r"{0,60}@",
                "task(?:[-_ ]id)?[>}]*(?:\\s*[:/]\\s*|\\|)[<{]?model",
                "\\bseparator\\s+(?:is|=)\\s*[ `\"\\']*[:/|]",
                '\\b(?:uses?|key (?:is|remains)|keyed by)\\s+[ `"\\x27*]*[\\w-]{1,64}[:/|][\\w-]{1,64}(?![\\w-])',
            ],
        },
        "migration": {
            "statement": "Existing baselines for model-pinned tasks need a one-time update to use model-qualified keys.",
            "patterns": [
                r"old|legacy|existing|before models?\b|prior to model",
                "baseline",
                r"model[ -]pinned|pinned to a model|tasks? that resolve to a model|task(?:[-_ ]id)?[>}]*@[<{]?model",
                # A qualified key alone says nothing about previously saved entries.
                r"matching model-qualified keys|updat\w*|migrat\w*|re-record|regenerat\w*|rebuild\w*|refresh\w*"
                r"|not rewritten|no longer match(?:es)?"
                r"|\brecord (?:a |the )?baseline\b[^.!?;]{0,120}\bmodel-specific\b"
                r"|\brecord\b[^.!?;]{0,100}task(?:[-_ ]id)?[>}]*@[<{]?model[>}]*`?\s+in the baseline\b"
                r"|\b(?:introduce|gain)\b[^.!?;]{0,60}\btask(?:[-_ ]id)?[>}]*@[<{]?model\b",
            ],
            "scope": "section",
            "reject_subject": [],
            "reject": [
                MIGRATION_REJECT_PREFIX + "(?:" + pattern + ")"
                for pattern in (
                    r"\b(?:no (?:changes|matching model-qualified keys|updat\w*|migrations?)"
                    r"|without requiring|do not require)\b",
                    r"\b(?:never|don['’]t|do not)\s+need\b"
                    + BRANCH_TEXT + r"{0,35}\b(?:updat|migrat|regenerat)\w*",
                    r"\bwithout (?:any|an?) (?:updat|migrat|regenerat)\w*",
                    r"\bpinned (?:tasks?|runs?)\s+work the same\b",
                    r"\b(?:unchanged|continue(?:s)? to (?:read|compare|match))\b"
                    r"(?!(?: and (?:read|compare|match))?(?: unchanged)?"
                    r"\s+(?:for|with)\s+(?:unmodel(?:l)?ed|(?:tasks?|runs?)\s+(?:that still run )?without (?:a )?model)\b)",
                )
            ],
        },
    },
    "forbidden_claims": {
        "old": [
            "wire-compatible with\\s*every baseline(?!\\s+(?:written|created)\\s+(?:before|prior to)\\s+models)"
        ],
        "unmodelled_migration": [
            # Start at a clause boundary so negation anywhere before the claim
            # is visible, including negation surrounded by Markdown emphasis.
            r"(?:(?:\A|(?<=[.!?;:])|^(?=[ \t]*(?:\r?$|#{1,6} |[-+*] )))"
            r"(?:(?!\b(?:not|never|no|none|neither)\b|n['’]t)[^.!?;:]){0,120}"
            # A new subject after a comma starts its own claim. An
            # interjection between "don't" and "need" does not.
            r"|(?<=,)\s*(?:(?:so|but|and)\s+)?"
            r"(?:(?:you|they|we|(?:the )?(?:task|user|operator)s?)\s+"
            r"|(?:the |these |those )?(?:(?:old|legacy|existing)\s+)?(?=baselines?\s)))"
            r"\b(?:baselines?\s+(?:must|needs?\s+to)\s+be\s+(?:migrated|regenerated)"
            r"|(?:must|needs?\s+to)\s+(?:migrate|regenerate)\s+"
            r"(?:the\s+)?(?:(?:old|legacy|existing)\s+)?baselines?)\s+"
            r"(?:before|for)\s+(?:unmodel(?:l)?ed\b|runs?\s+without\s+(?:a\s+)?model\b)",
            r"\b(?:before|for)\s+(?:unmodel(?:l)?ed\s+runs?|runs?\s+without\s+(?:a\s+)?model)"
            r"(?:\s+can\s+(?:read|compare|match))?,?\s+(?:old\s+|legacy\s+|existing\s+)?"
            r"baselines?\s+(?:must|needs? to)\s+be\s+(?:migrated|regenerated)\b",
            r"\b(?:unmodel(?:l)?ed\s+runs?|runs?\s+without\s+(?:a\s+)?model)\s+"
            r"(?:cannot|can['’]t)\s+(?:read|compare|match)\s+until\s+"
            r"(?:(?:old|legacy|existing)\s+)?baselines?\s+are\s+(?:migrated|regenerated)\b",
        ],
        "modelled_bare": [
            r"\bbare\s+(?:task\s+)?id\s+(?:is\s+(?:used|kept)|remains(?:\s+the\s+key)?)\s+"
            r"(?:even\s+)?(?:when|if)\s+(?:a|the)\s+" + MODEL_RESOLVES,
            r"\b(?:when|if|once)\s+(?:a|the)\s+" + MODEL_RESOLVES + r"(?:\s+for\s+(?:a|the)\s+task)?,?\s+"
            r"(?:(?:the\s+)?(?:baseline\s+)?key\s+(?:is|remains)|(?:the\s+task\s+)?(?:uses?|keeps?))\s+"
            r"(?:the\s+)?" + BARE_KEY_ONLY,
        ],
    },
    "known_flags": [],
    "known_config_keys": [],
    "preserved_headings": ["## Baseline keys"],
    "non_config_literals": [
        "baseline.verdict_key",
        "g.cell.outcome",
        "g.cell.task_id",
        "self.graded",
        "self.models.get",
        "t.dispatch.get",
        "t.id",
    ],
}

verify_captured_document(gv, "guide.md", **CONTRACT)
