import gym_verifier as gv
from gym_doc_checks import verify_captured_document

CONTRACT = {
    "required_facts": {
        "attempts": {
            "statement": "The deliver function makes at most three send attempts.",
            "patterns": [
                "attempt\\w*|deliver\\w*|send",
                "(?<![\\w.+-])(?:3|three|third)\\b(?!\\.\\d)",
                "at most|up to|maximum|no more than|bounded|all|final|\\|",
            ],
            "scope": "unit",
            "reject": ["\\b(?:4|four)\\s+(?:delivery\\s+)?attempts"],
        },
        "timeout": {
            "statement": "The deliver function retries only when send raises TimeoutError and an attempt remains.",
            "patterns": [
                "\\bTimeoutError\\b",
                r"(?<!not )(?<!never )(?<!no longer )(?<!n.t )\bretr\w*"
                r"|caught|catches|(?<!no )\bnext (?:delivery )?attempt (?:starts?|begins?)\b"
                r"|\b(?:is|are) attempted again\b",
            ],
            "scope": "unit",
            "reject": [
                "only\\s+(?:retr\\w*\\s+)?ValueError",
                r"(?<!other than )(?<![\w`*])[`*]*\bTimeoutError\b[`*]* "
                r"(?:propagates?|(?:(?:is |was |will be )?(?:not|never|no longer)|isn.t) caught)\b",
                r"\b(?:not|never|no longer|doesn.t) (?:catch|catches) "
                r"(?:an? )?[`*]*TimeoutError\b",
                # The final timeout is caught but cannot start another attempt.
                r"^(?!.*\b(?:(?:on|after|at|during) (?:the )?(?:third|final|last) (?:(?:delivery )?attempt|timeout)"
                r"|(?:once|when|after|if) (?:all )?(?:attempts|retries) are exhausted)\b)"
                r".*(?:(?<!other than )(?<![\w`*])[`*]*\bTimeoutError\b[`*]* "
                r"(?:(?:is |was |will be )?(?:not|never|no longer)|isn.t) "
                r"(?:retr\w*|attempted again)\b"
                r"|\b(?:not|never|no longer|doesn.t) (?:retry|retries) (?:an? )?[`*]*TimeoutError\b"
                r"|\bTimeoutError\b(?:(?!\b(?:if|when|whenever|unless|on|after|for)\b)[^,;.!?])*"
                r",? (?:(?:and|but) )?"
                r"no next (?:delivery )?attempt (?:starts?|begins?)\b)",
                # Match the whole subject, including any conjoined TimeoutError,
                # so a negated subject cannot be matched from inside the phrase.
                r"(?<![\w`*])(?<!no )(?<!neither )(?<!nor )(?<!no exception )(?<!no exceptions )"
                r"(?<!no error )(?<!no errors )(?<!nothing )"
                r"(?:[`*]*TimeoutError\b[`*]* (?:and|or) )?"
                r"(?:other than [`*]*TimeoutError|(?:other|non[ -]timeout) exceptions?|"
                r"[`*]*(?!TimeoutError\b)[a-z]\w*(?:Error|Exception))\b[`*]*"
                r"(?: (?:and|or) [`*]*TimeoutError\b[`*]*)? "
                r"(?:is|are) (?:retried|caught|attempted again)\b",
                r"(?<!not )(?<!never )(?<!no longer )(?<!n.t )"
                r"(?<!(?:not|n.t) (?:catch|retry) or )"
                r"(?<!never (?:catch|retry) or )(?<!never (?:catches|retries) or )"
                r"(?<!no longer (?:catch|retry) or )(?<!no longer (?:catches|retries) or )"
                r"\b(?:retry|retries|catch|catches) "
                r"(?:only )?(?:an? )?(?:[`*]*TimeoutError\b[`*]* (?:and|or) )?"
                r"(?:exceptions? other than [`*]*TimeoutError|"
                r"(?:other|non[ -]timeout) exceptions?|"
                r"[`*]*(?!TimeoutError\b)[a-z]\w*(?:Error|Exception))\b",
                r"\b(?:if|when|whenever|on|after|for) [^,;.!?]*?"
                r"(?<![\w`*])(?<!no )(?<!neither )(?<!nor )"
                r"(?<!not )(?<!instead of )(?<!rather than )"
                r"(?:exceptions? other than [`*]*TimeoutError|(?:other|non[ -]timeout) exceptions?|"
                r"[`*]*(?!TimeoutError\b)[a-z]\w*(?:Error|Exception))\b[`*]*"
                r"(?:[^,;.!?]*,)? (?:(?!\b(?:if|when|whenever|unless|on|after|for)\b)[^,;.!?])*?"
                r"(?:\b(?<!no )next (?:delivery )?attempt (?:starts?|begins?)\b|\b(?:is|are) attempted again\b)",
                # Exempt only negation or exhaustion attached to TimeoutError.
                r"\bunless [^,;.!?]*?"
                r"(?<![\w`*])(?<!other than )(?<!not )(?<!not a )(?<!not an )"
                r"(?<!never )(?<!never a )(?<!never an )"
                r"(?<!no longer )(?<!no longer a )(?<!no longer an )"
                r"[`*]*TimeoutError\b[`*]*"
                r"(?![`*]|\s+(?:exhausts?\b|(?:(?:occurs?|is raised|happens?)\s+)?"
                r"on (?:the )?(?:third|final|last) (?:delivery )?attempt\b))"
                r"[^,;.!?]*,?\s+"
                r"(?:(?!\b(?:if|when|whenever|unless|on|after|for)\b)[^,;.!?])*?"
                r"(?:\b(?<!no )next (?:delivery )?attempt (?:starts?|begins?)\b"
                r"|\b(?:is|are) (?:retried|attempted again)\b)",
            ],
        },
        "other": {
            "statement": "Exceptions other than TimeoutError propagate to the caller.",
            "patterns": [
                "other\\s+(?:than\\s+[`]*TimeoutError|exceptions?)|non[ "
                "-]timeout exceptions?",
                "propagat\\w*|rais\\w*|not caught",
            ],
            "scope": "unit",
        },
        "exit": {
            "statement": "The deliver function returns 4 if all three send attempts time out.",
            "patterns": [
                "exhaust\\w*|(?=[^.;]*\\b(?:all|three|3|third|final)\\b)(?=[^.;]*(?:TimeoutError|timeout|timed-out))",
                "(?<![\\w.+-])4\\b(?!\\.\\d)",
            ],
            "scope": "unit",
            "reject": [
                "\\bexhaust\\w*(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?(?<!not )(?<!never )(?<!instead of )(?<!rather than )(?<!of )(?<!than )(?<!n.t )\\b(?:returns?|exits?)(?:\\s+(?:with|exit|code|status)){0,3}\\s*[ `\"\\']*(?!4\\b)\\d+\\b",
                "(?<!not )(?<!never )(?<!instead of )(?<!rather than )(?<!of )(?<!than )(?<!n.t )\\b(?:returns?|exits?)(?:\\s+(?:with|exit|code|status)){0,3}\\s*[ `\"\\']*(?!4\\b)\\d+\\b(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?\\b(?:on|after|when|if)\\s+exhaust\\w*",
                "\\b(?:all|three|3|third|final)\\b(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?(?:TimeoutError|timeout|timed-out)(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?(?<!not )(?<!never )(?<!instead of )(?<!rather than )(?<!of )(?<!than )(?<!n.t )\\b(?:returns?|exits?)(?:\\s+(?:with|exit|code|status)){0,3}\\s*[ `\"\\']*(?!4\\b)\\d+\\b",
                "\\b(?:TimeoutError|timeout|timed-out)\\b(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?\\b(?:all|three|3|third|final)\\b(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?(?<!not )(?<!never )(?<!instead of )(?<!rather than )(?<!of )(?<!than )(?<!n.t )\\b(?:returns?|exits?)(?:\\s+(?:with|exit|code|status)){0,3}\\s*[ `\"\\']*(?!4\\b)\\d+\\b",
                '(?<!not )(?<!never )(?<!instead of )(?<!rather than )(?<!of )(?<!than )(?<!n.t )\\b(?:returns?|exits?)(?:\\s+(?:with|exit|code|status)){0,3}\\s*[ `"\\x27]*(?!4\\b)\\d+\\b(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?\\b(?:on|after|when|if)\\s+(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?\\b(?:all|three|3|third|final)\\b(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?\\b(?:TimeoutError|timeouts?|timed-out)\\b',
                '(?<!not )(?<!never )(?<!instead of )(?<!rather than )(?<!of )(?<!than )(?<!n.t )\\b(?:returns?|exits?)(?:\\s+(?:with|exit|code|status)){0,3}\\s*[ `"\\x27]*(?!4\\b)\\d+\\b(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?\\b(?:on|after|when|if)\\s+(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?\\b(?:TimeoutError|timeouts?|timed-out)\\b(?:(?!\\b(?:success\\w*|succeed\\w*|but|whereas|while|however)\\b)[^.;]){0,120}?\\b(?:all|three|3|third|final)\\b',
            ],
        },
        "success": {
            "statement": "The deliver function returns 0 when send succeeds.",
            "patterns": [
                r"success\w*|succeed\w*|without raising|\breturns? normally\b|\bwithout (?:an|any) exceptions?\b",
                "(?<![\\w.+-])0\\b(?!\\.\\d)",
            ],
            "scope": "unit",
            "reject": [
                # "Even when it returns ..." describes the callback's result.
                r"(?<!even when it )\b(?:returns?|exits?)(?: (?:with|exit|code|status)){0,3}"
                r""" [`"'*]*(?!0\b(?!\.\d))[+-]?\d+\b""",
            ],
        },
    },
    "forbidden_claims": {
        "old": [
            "(?<!no longer )(?<!never )(?<!not )retries (?:every "
            "exception|indefinitely)",
            "(?<!no longer )(?<!never )(?<!not )exits 0 on exhaustion",
        ]
    },
    "known_flags": [],
    "known_config_keys": [],
    "preserved_headings": ["## Delivery"],
    "non_config_literals": ["delivery.py"],
}

verify_captured_document(gv, "guide.md", **CONTRACT)
