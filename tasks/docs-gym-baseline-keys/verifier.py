import gym_verifier as gv
from gym_doc_checks import check_document

CONTRACT = {
    "required_facts": {
        "bare": {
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
            "patterns": [
                r"pinned to a model|tasks? that resolve to a model|model[ -]pinned"
                r"|task[ -](?:pinned|level|pin)|pinned model|(?:tasks?|cells?|runs?)\s+with a model"
                r"|with a model,?\s+(?:the\s+)?(?:baseline\s+)?key"
                r"|model (?:resolved|selected|specified|provided)|non[ -]empty model"
                r"|\bmodel\s+(?:is\s+)?(?:pinned|supplied|resolved|selected|specified|provided)\b"
                r'|\bpinned\s+to\s+[ `"\x27*]*[\w-]{1,64}\b|\bpinned\s+(?:tasks?|runs?)\b'
                r"|\b(?:a|the) model resolves\b|\b(?:has|with) an? (?:resolved|effective) model\b"
                r"""|\bthe resolved model\b(?!\s+(?:is\s+)?[`"']?"""
                r"""(?:unset|empty|missing|absent|falsy|none|null|not\s+[`"']?set)\b)"""
                r"|(?<!not\s)(?<!never\s)(?<!without\s)(?<!n['’]t\s)\bpin(?:s|ning)? (?:a|the) model\b"
                r"|^(?:(?:effective|resolved) )?model \| (?:baseline )?key"
                r"(?: \| [^|]+)* : \| (?:`?set`?|a model from [^|]+) \|"
                r" [`<{]*task(?:[-_ ]id)?[>}]*@[<{]?model[>}`]* \|",
                r"[<{]?task(?:[-_ ]id)?[>}]*@[<{]?model[>}]*"
                r"""|task[-_ ]id[ `"']*(?:\s*\+|\s*,|\s+followed by)?\s*[ `"']*@[ `"']*"""
                r"""(?:\s*\+|\s*,)?\s*(?:then|and|followed by)?\s*(?:the\s+)?[ `"']*model"""
                r"|separated by\s*[`']*@|\btask[-_ ]id\b[^@\r\n.;]{0,100}@[^\r\n.;]{0,100}?\bmodel\b"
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
                "\\b(?:key (?:is|remains)|keys? (?:use|keep)|keyed by)\\s+(?:the\\s+)?bare\\s+(?:task\\s+)?id",
                "task(?:[-_ ]id)?[>}]*(?:\\s*[:/]\\s*|\\|)[<{]?model",
                "\\bseparator\\s+(?:is|=)\\s*[ `\"\\']*[:/|]",
                '\\b(?:uses?|key (?:is|remains)|keyed by)\\s+[ `"\\x27*]*[\\w-]{1,64}[:/|][\\w-]{1,64}(?![\\w-])',
            ],
        },
        "migration": {
            "patterns": [
                r"old|legacy|existing|before models?\b|prior to model",
                "baseline",
                r"model[ -]pinned|pinned to a model|tasks? that resolve to a model|task(?:[-_ ]id)?[>}]*@[<{]?model",
                # A qualified key alone says nothing about previously saved entries.
                r"matching model-qualified keys|updat\w*|migrat\w*|re-record|regenerat\w*|rebuild\w*|refresh\w*"
                r"|(?:read|compare[ds]?|match(?:es)?) unchanged|continue(?:s)? to (?:read|compare|match)"
                r"|not rewritten|no longer match(?:es)?",
            ],
            "scope": "section",
            "reject_subject": [
                "model[ -]pinned|pinned to a model|tasks? that resolve to a model"
            ],
            "reject": [
                "no (?:changes|matching model-qualified keys|updat\\w*|migration)|unchanged|without requiring|do not require"
            ],
        },
    },
    "forbidden_claims": {
        "old": [
            "wire-compatible with\\s*every baseline(?!\\s+(?:written|created)\\s+(?:before|prior to)\\s+models)"
        ],
        "unmodelled_migration": [
            # Match an adjective with its noun so a negated subject cannot
            # match again starting at "baseline".
            r"(?<!no\s)(?<!neither\s)(?<!none\sof\sthe\s)\b"
            r"(?:(?:old|legacy|existing)\s|(?<!old\s)(?<!legacy\s)(?<!existing\s))"
            r"baselines?\s+(?:must|needs? to)\s+be\s+(?:migrated|regenerated)\s+"
            r"(?:before|for)\s+(?:unmodel(?:l)?ed\b|runs? without (?:a )?model\b)",
            r"(?<!not\s)(?<!never\s)(?<!n.t\s)(?<!no\s)\b(?:must|needs?\s+to)\s+"
            r"(?:migrate|regenerate)\s+(?:the\s+)?(?:old\s+|legacy\s+|existing\s+)?"
            r"baselines?\s+(?:before|for)\s+(?:unmodel(?:l)?ed\b|runs? without (?:a )?model\b)",
            r"\b(?:before|for)\s+(?:unmodel(?:l)?ed\s+runs?|runs?\s+without\s+(?:a\s+)?model)"
            r"(?:\s+can\s+(?:read|compare|match))?,?\s+(?:old\s+|legacy\s+|existing\s+)?"
            r"baselines?\s+(?:must|needs? to)\s+be\s+(?:migrated|regenerated)\b",
        ],
        "modelled_bare": [
            r"\bbare\s+(?:task\s+)?id\s+(?:is\s+(?:used|kept)|remains(?:\s+the\s+key)?)\s+"
            r"(?:even\s+)?(?:when|if)\s+(?:a|the)\s+model\s+resolves\b",
            r"\b(?:when|if|once)\s+(?:a|the)\s+model\s+resolves(?:\s+for\s+(?:a|the)\s+task)?,?\s+"
            r"(?:(?:the\s+)?(?:baseline\s+)?key\s+(?:is|remains)|(?:the\s+task\s+)?(?:uses?|keeps?))\s+"
            r"(?:the\s+)?bare\s+(?:task\s+)?id\b",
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

check_document(gv, gv.workspace_text("guide.md"), **CONTRACT)
gv.passed()
