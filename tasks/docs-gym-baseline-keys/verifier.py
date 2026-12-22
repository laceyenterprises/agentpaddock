import gym_verifier as gv
from gym_doc_checks import MARKDOWN_LIST_ITEM, verify_captured_document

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
    r"\b(?:model[ -]pinned|pinned (?:tasks?|cells?|runs?|to a model)"
    r"|model(?:l)?ed (?:tasks?|cells?|runs?)"
    r"|(?:tasks?|cells?|runs?) (?:that (?:resolve to|pin)|with) a model"
    r"|task(?:[-_ ]id)?[>}]*@[<{]?model)\b"
)
MODEL_VALUE = r"""model\b(?![`"'*_]*[ \t-]+(?:suffix|component|field|key|name)s?\b)"""
ABSENT_MODEL = (
    r"\b(?:unmodel(?:l)?ed|falsy)\b"
    rf"|\b(?:no |without (?:a )?)(?:(?:run[ -]level|resolved|effective) )?{MODEL_VALUE}"
    r"|\bmodel (?:is )?(?:unset|empty|missing)\b"
    rf"|\bnever resolves? (?:to )?a {MODEL_VALUE}"
)
UNMODELLED_SUBJECT = (
    rf"(?:{ABSENT_MODEL}|\bunpinned\b"
    r"|\bunless (?:an? |the )?(?:tasks?|cells?|runs?) resolves? (?:to )?a model\b"
    r"|\bunless (?:a|the) model (?:is|gets) (?:pinned|resolved|set|specified)\b"
    r"|\b(?:tasks?|cells?|runs?) (?:that )?(?:do|does)(?: not|n['’]t)"
    rf" (?:pin|resolve(?: to)?|have) (?:a |the )?{MODEL_VALUE})"
)
# A sentence, list item or table row can connect the mismatch to both sides.
MIGRATION_ITEM_BOUNDARY = rf"\|\s*\||(?:^|\n){MARKDOWN_LIST_ITEM}"
MIGRATION_BOUNDARY = rf"(?:^|[.!?;]|{MIGRATION_ITEM_BOUNDARY})"
MIGRATION_TEXT = rf"(?:(?!{MIGRATION_ITEM_BOUNDARY}|{CONTRAST})[^.!?;])"
NO_MIGRATION_STATEMENT = (
    r"\s*[*_]*no migrations? (?:is|are) (?:needed|required)[*_]*(?=\s*(?:[.!?;]|$))"
)
# Dots in filenames, identifiers and common abbreviations stay in the clause.
NO_MIGRATION_BREAK = r"(?:(?<!\be\.g)(?<!\bi\.e)\.(?!\w)|[!?;])"
INLINE_DASH = r"[ \t][-–—][ \t]"
NO_MIGRATION_BOUNDARY = rf"(?:^|{NO_MIGRATION_BREAK}|{MIGRATION_ITEM_BOUNDARY})"
NO_MIGRATION_TEXT = (
    rf"(?:(?!{MIGRATION_ITEM_BOUNDARY}|{CONTRAST}|{NO_MIGRATION_BREAK})[\s\S])"
)
SCOPED_NO_MIGRATION = (
    rf"(?:{NO_MIGRATION_BOUNDARY}|{CONTRAST})(?={NO_MIGRATION_TEXT}*{UNMODELLED_SUBJECT})"
    rf"(?!{NO_MIGRATION_TEXT}*{MIGRATION_SUBJECT})"
    rf"{NO_MIGRATION_TEXT}*(?:{NO_MIGRATION_BREAK}|{INLINE_DASH}){NO_MIGRATION_STATEMENT}"
)
# Skip denials attached to the preceding unmodelled clause or sentence.
# The atomic group prevents backtracking into a denial already skipped.
UNQUALIFIED_NO_MIGRATION = (
    rf"\A(?:(?>{SCOPED_NO_MIGRATION}|[\s\S]))*?"
    rf"(?:{NO_MIGRATION_BOUNDARY}|{INLINE_DASH}){NO_MIGRATION_STATEMENT}"
)
OLD_BASELINE_ADJECTIVE = r"(?:old|legacy|existing|saved)"
OLD_BASELINE = rf"\b{OLD_BASELINE_ADJECTIVE}\b|\bbefore models?\b|\bprior to model"
NO_BASELINE_ENTRY = r"\b(?:has|have) no entr(?:y|ies) under"
BASELINE_MISMATCH = (
    rf"(?={MIGRATION_TEXT}{{0,240}}(?:{OLD_BASELINE}))"
    rf"(?={MIGRATION_TEXT}{{0,240}}\bbaselines?\b)"
    rf"(?={MIGRATION_TEXT}{{0,240}}{MIGRATION_SUBJECT})"
    rf"(?={MIGRATION_TEXT}{{0,240}}\b(?:keys?|entr(?:y|ies))\b)"
    rf"{MIGRATION_TEXT}{{0,240}}?"
    rf"(?:\b(?:(?:does|do)(?: not|n['’]t)|will not|won['’]t) (?:match|equal)\b"
    rf"|\b(?:is|are) different from\b"
    rf"|\b(?:is|are) not (?:matched to|compared (?:with|against|to))\b"
    rf"|{NO_BASELINE_ENTRY} (?:that|the) (?:[^|.!?;]{{0,40}} )?key\b)"
)
MISSING_BASELINE_ENTRY = (
    rf"{MIGRATION_SUBJECT}{MIGRATION_TEXT}{{0,120}}\bkey\b{MIGRATION_TEXT}{{0,80}}[.!?]\s+"
    rf"(?={MIGRATION_TEXT}{{0,120}}(?:{OLD_BASELINE}))"
    rf"(?={MIGRATION_TEXT}{{0,120}}\bbaselines?\b)"
    rf"{MIGRATION_TEXT}{{0,120}}?{NO_BASELINE_ENTRY} that key\b"
)
MIGRATION_CONTRAST = r"\b(?:but|while|whereas)\b"
ALL_OLD_BASELINES = rf"\b(?:all|any|every|no)\s+{OLD_BASELINE_ADJECTIVE}\s+baselines?\b"
# A denial can share either adjacent branch's subject unless it explicitly
# refers to baselines without a model. "Otherwise" already switches cases.
# Without a pinned subject, reject only blanket claims about old baselines.
MIGRATION_REJECT_PREFIX = (
    rf"(?:{MIGRATION_BOUNDARY}|{CONTRAST})"
    rf"(?:"
    rf"(?!{MIGRATION_TEXT}*{UNMODELLED_SUBJECT})(?:"
    rf"(?={MIGRATION_TEXT}*(?:{MIGRATION_SUBJECT}|{ALL_OLD_BASELINES}))"
    rf"|(?={MIGRATION_TEXT}*{MIGRATION_CONTRAST}{MIGRATION_TEXT}*{MIGRATION_SUBJECT}))"
    rf"|(?={MIGRATION_TEXT}*{MIGRATION_SUBJECT})"
    rf"{MIGRATION_TEXT}*{MIGRATION_CONTRAST}(?!{MIGRATION_TEXT}*{UNMODELLED_SUBJECT})"
    rf"){MIGRATION_TEXT}*?"
)

CONTRACT = {
    "required_facts": {
        "bare": {
            "statement": "When no model is resolved, the baseline key is the task ID alone.",
            "patterns": [
                ABSENT_MODEL
                # Short values describe model resolution only in a model column.
                + r"|^(?:(?:effective|resolved) )?model \| (?:baseline )?key"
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
            "statement": (
                "A bare task-ID entry in an old baseline cannot be used for comparison with a model-pinned task "
                "because that task looks up a model-qualified key. Explaining that mismatch or saying to update "
                "old baselines to model-qualified keys for those tasks satisfies this fact."
            ),
            "patterns": [
                OLD_BASELINE,
                "baseline",
                MIGRATION_SUBJECT,
                # A qualified key alone says nothing about previously saved entries.
                r"matching model-qualified keys|updat\w*|migrat\w*|re-record|regenerat\w*|rebuild\w*|refresh\w*"
                r"|not rewritten|no longer match(?:es)?"
                r"|\brecord (?:a |the )?baseline\b[^.!?;]{0,120}\bmodel-specific\b"
                r"|\brecord\b[^.!?;]{0,100}task(?:[-_ ]id)?[>}]*@[<{]?model[>}]*`?\s+in the baseline\b"
                r"|\b(?:introduce|gain)\b[^.!?;]{0,60}\btask(?:[-_ ]id)?[>}]*@[<{]?model\b"
                rf"|{BASELINE_MISMATCH}|{MISSING_BASELINE_ENTRY}",
            ],
            "scope": "section",
            "preserve_list_boundaries": True,
            "reject_subject": [],
            "reject": [
                UNQUALIFIED_NO_MIGRATION,
                *(
                    MIGRATION_REJECT_PREFIX + "(?:" + pattern + ")"
                    for pattern in (
                        r"\b(?:no (?:changes|matching model-qualified keys|updat\w*|migrations?)"
                        r"|without requiring|do not require)\b",
                        r"\bno (?:old |legacy |existing |saved )?baselines? needs?\b"
                        + MIGRATION_TEXT
                        + r"{0,35}\b(?:updat|migrat|regenerat)\w*",
                        r"\b(?:never|don['’]t|do not)\s+need\b"
                        + BRANCH_TEXT
                        + r"{0,35}\b(?:updat|migrat|regenerat)\w*",
                        r"\bwithout (?:any|an?) (?:updat|migrat|regenerat)\w*",
                        r"\bpinned (?:tasks?|runs?)\s+work the same\b",
                        r"\b(?:unchanged(?!\s+(?:on disk|in storage))"
                        r"|continue(?:s)? to (?:read|compare|match)|still (?:compare|match))\b",
                    )
                ),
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
