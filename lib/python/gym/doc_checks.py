"""Deterministic documentation assertions; captured text is never executed.

Required facts match bounded Markdown units or legacy sections,
with whitespace normalized. Stale claims still match the original text.
Only dotted identifiers in the declared config namespaces are config keys.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

_LONG_FLAG = r"--[A-Za-z][A-Za-z0-9_-]*"
_FLAG = re.compile(rf"(?<![\w-]){_LONG_FLAG}")
_KEY = re.compile(
    r"(?<![\w.-])[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*)+(?![\w-]|\.[A-Za-z_])"
)
_HEADING = re.compile(r"^ {0,3}#{1,6} .+?$", re.MULTILINE)
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_TASK_FILENAMES = {"surface.py", "guide.md", "change.diff", "bench-result.json"}
MAX_LINE_LENGTH = 2048
MAX_FACT_WINDOW = 8192
MARKDOWN_LIST_ITEM = r"[ \t]*(?:>[ \t]*)*(?:[-+*]|\d+[.)])[ \t]+"


def normalize_fact_text(text: str, *, preserve_list_boundaries: bool = False) -> str:
    if preserve_list_boundaries:
        return "\n".join(
            " ".join(item.split())
            for item in re.split(rf"\n(?={MARKDOWN_LIST_ITEM})", text)
        ).strip()
    return " ".join(text.split())


def _headings(lines: Sequence[str]) -> set[str]:
    headings = set()
    fence = None
    for line in lines:
        marker = _FENCE.match(line)
        if fence:
            if (
                marker
                and marker[1][0] == fence[0]
                and len(marker[1]) >= len(fence)
                and not marker[2].strip()
            ):
                fence = None
        elif marker:
            fence = marker[1]
        elif _HEADING.fullmatch(line):
            headings.add(line.rstrip())
    return headings


def _fact_windows(
    lines: Sequence[str], *, preserve_list_boundaries: bool = False
) -> list[str]:
    """Keep lists together under a heading; never join separate sections.

    Oversized sections fall back to paragraphs. Oversized paragraphs fail
    closed for facts rather than allowing arbitrary document-wide matching.
    Preserve a newline before Markdown list markers when the fact uses them
    to distinguish separate claims from inline punctuation.
    """
    headings = _headings(lines)
    sections = []
    current = []
    headed = False

    def flush():
        if not current:
            return
        section = "\n".join(current)
        if headed and len(section) <= MAX_FACT_WINDOW:
            sections.append(section)
        else:
            sections.extend(
                paragraph
                for paragraph in re.split(r"\n\s*\n", section)
                if len(paragraph) <= MAX_FACT_WINDOW
            )

    for line in lines:
        if line.rstrip() in headings:
            flush()
            current = []
            headed = True
        current.append(line)
    flush()
    return [
        normalize_fact_text(section, preserve_list_boundaries=preserve_list_boundaries)
        for section in sections
    ]


MAX_FACT_UNIT = 2048
_LIST_ITEM = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")
_OPTION_HEADER = re.compile(
    r"[ `*_]*(?:(?:allowed|valid|possible|accepted|supported)[ -]+values"
    r"|choices|options|values)[ `*_]*",
    re.I,
)
_KEY_HEADER = re.compile(
    r"[ `*_]*(?:config[ -]+key|key|setting|name|field|property|parameter|option)[ `*_]*",
    re.I,
)
_DEFAULT_KEY = (
    r"(?<![\w.-])(?:[a-z][a-z0-9-]*(?:[._][a-z0-9-]+)+|--[a-z][\w-]*)(?![\w-])"
)
_BARE_KEY = r"[a-z][a-z0-9-]*"
_DEFAULT_SUBJECT = re.compile(rf"`({_BARE_KEY})`|{_DEFAULT_KEY}", re.I)
_KEY_WRAPPERS = r"""[`"'*]*"""
_PREDICATE_PREFIX = rf"{_KEY_WRAPPERS}(?:,\s+which)?"
_DEFAULT_VERB_PATTERN = rf"{_PREDICATE_PREFIX}\s+defaults?\b"
_KEY_PREDICATE = re.compile(
    rf"{_PREDICATE_PREFIX}(?:\s+(?:defaults?|accepts?|supports?|allows?|"
    r"has|selects?|sets?|controls?)\b|[:=])",
    re.I,
)
_DEFAULT_VERB = re.compile(_DEFAULT_VERB_PATTERN, re.I)
_DEFAULT_FOR = re.compile(r"\bdefaults?(?: (?:value|setting))? (?:for|of)$", re.I)
_NON_KEY = re.compile(
    r"(?:[a-z]\.[a-z]|.+\.(?:toml|ini|json|ya?ml|cfg|conf|md|py|env|[cm]?js|tsx?|sh))",
    re.I,
)
_DEFAULT_SENTENCE_SPLIT = r"(?<!\bi\.e\.)(?<!\be\.g\.)(?<=[.!?])\s+"
_DEFAULT_CLAUSE_SPLIT = (
    rf"[,;]\s+(?=(?:(?:and|but|while|whereas)\s+)?"
    rf"(?:{_KEY_WRAPPERS}(?:{_DEFAULT_KEY}|`{_BARE_KEY}`){_DEFAULT_VERB_PATTERN}"
    r"|(?:the\s+)?default(?:\s+(?:value|setting))?\s+(?:for|of)\b))"
)


def _default_subject(text, target_keys, *, label=True):
    fallback = ""
    wrappers = " `\"'*"
    for match in _DEFAULT_SUBJECT.finditer(text):
        key = (match[1] or match[0]).casefold()
        prefix = text[: match.start()].rstrip(wrappers)
        suffix = text[match.end() :]
        if key in target_keys:
            fallback = key
        elif _NON_KEY.fullmatch(key):
            continue
        elif match[1]:
            # A bare code span can be an option value in prose.
            if fallback in target_keys:
                continue
            if _DEFAULT_FOR.search(prefix) or _DEFAULT_VERB.match(suffix):
                return key
            if label and not prefix and not suffix.strip(wrappers) and not fallback:
                fallback = key
            continue
        elif not prefix and ("." in key or not suffix.strip(wrappers)) and not fallback:
            fallback = key
        if _DEFAULT_FOR.search(prefix) or _KEY_PREDICATE.match(text, match.end()):
            return key
    return fallback


@dataclass(frozen=True)
class _FactUnit:
    text: str
    default_text: str | None = None
    claim_texts: tuple[str, ...] = ()
    oversized: bool = False


def _table_cells(line: str) -> list[str]:
    """Split Markdown cells on unescaped pipes and decode escaped pipes."""
    cells = []
    current = []
    backslashes = 0
    for char in line.strip():
        if char == "|" and backslashes % 2 == 0:
            cells.append("".join(current).strip())
            current = []
        elif char == "|":
            current.pop()  # Remove the escape, retaining preceding backslashes.
            current.append(char)
        else:
            current.append(char)
        backslashes = backslashes + 1 if char == "\\" else 0
    cells.append("".join(current).strip())
    if cells and not cells[0]:
        cells.pop(0)
    if cells and not cells[-1]:
        cells.pop()
    return cells


def _fact_units(
    lines: Sequence[str],
    known_config_keys=(),
    known_flags=(),
    *,
    default_claims=False,
    scoped_rejection=False,
) -> list[_FactUnit]:
    """Sentences, wrapped list items, and table rows with their header.

    Headings supply context. A colon introduction reaches the following
    list. Adjacent literal-only items form one enum unit; independent
    sibling assertions never join. Blank lines end that introduction.
    List continuations may contain multiple sentences, while independent
    outcome clauses are separated to prevent swapped values.
    Overlong list items and rows fail closed; sentences and literal lists
    also have a length limit, including their context. Default claim units
    omit fenced examples and option columns. Prose inherits a subject within
    its paragraph or list item, then from its heading. Explicit default
    columns isolate bare values from prose claims in other cells.
    Scoped rejection also checks headings and table headers independently.
    Both modes retain a marker for oversized units.
    """
    units = []
    heading = ""
    intro = ""
    pending = []
    is_item = False
    header = []
    literals = []
    literals_overlong = False
    fence = None
    target_keys = {
        alias.casefold()
        for key in (*known_config_keys, *known_flags)
        for alias in (key, key.rsplit(".", 1)[-1])
    }

    def subject_of(text):
        return _default_subject(text, target_keys)

    def clause_subject(text):
        clause = re.sub(r"^(?:and|but|while|whereas)\s+", "", text.strip(), flags=re.I)
        return _default_subject(clause, target_keys, label=False)

    def mark_oversized():
        if default_claims or scoped_rejection:
            units.append(_FactUnit("", oversized=True))

    def add(raw, default_text=None, claim_texts=(), *, candidate=None):
        if len(raw) > MAX_FACT_UNIT:
            mark_oversized()
            return
        if candidate is None or candidate:
            units.append(
                _FactUnit(
                    re.sub(
                        r"\s+", " ", raw if candidate is None else candidate
                    ).strip(),
                    default_text,
                    tuple(re.sub(r"\s+", " ", claim).strip() for claim in claim_texts),
                )
            )

    def add_prose(raw, claim, subject):
        if default_claims:
            claim = (
                claim
                if not target_keys or not subject or subject in target_keys
                else ""
            )
            add(raw, claim_texts=(claim,), candidate=claim)
        else:
            add(raw)

    def finish_literals():
        nonlocal literals, literals_overlong
        if literals and not literals_overlong:
            claim = " ".join((intro, *literals))
            subject = subject_of(intro) or subject_of(heading.lstrip("# "))
            add_prose(" ".join((heading, claim)), claim, subject)
        literals = []
        literals_overlong = False

    def flush():
        nonlocal pending, intro, literals_overlong
        raw = " ".join(pending)
        pending = []
        if is_item and re.fullmatch(r"[ `]*[\w-]+[ `.,;]*", raw) and (intro or heading):
            if not literals_overlong:
                if (
                    len(heading)
                    + len(intro)
                    + sum(len(v) + 1 for v in literals)
                    + len(raw)
                    + 2
                    > MAX_FACT_UNIT
                ):
                    literals_overlong = True
                    mark_oversized()
                else:
                    literals.append(raw.rstrip(" .,;"))
            return
        finish_literals()
        if not raw:
            intro = ""
            return
        if is_item and len(raw) > MAX_FACT_UNIT:
            mark_oversized()
            intro = ""
            return
        # Keep identifiers and decimals intact when separating assertions.
        outcome_split = r";\s*(?=(?:success|exhaustion|invalid)\b)|,?\s+(?:and\s+)?(?=[024]\s+(?:for|on|after|if|when|with|otherwise)\b)"
        split = outcome_split if is_item else r"(?<=[.!?])\s+|" + outcome_split
        if scoped_rejection:
            split = _DEFAULT_SENTENCE_SPLIT + "|" + outcome_split
        prose_intro = intro if not is_item or intro.endswith(":") else ""
        subject = ""
        if default_claims:
            split = "|".join(
                (_DEFAULT_SENTENCE_SPLIT, _DEFAULT_CLAUSE_SPLIT, outcome_split)
            )
            subject = subject_of(prose_intro) or subject_of(heading.lstrip("# "))
        for part in re.split(split, raw, flags=re.I):
            if default_claims:
                subject = clause_subject(part) or subject
            claim = " ".join((prose_intro, part)) if is_item else part
            add_prose(" ".join((heading, prose_intro, part)), claim, subject)
        if raw.endswith(":"):
            intro = raw
        elif not is_item and any(
            token in set(_KEY.findall(raw)) | set(_FLAG.findall(raw))
            for token in (*known_config_keys, *known_flags)
        ):
            # A key followed by a literal-only enum list is an introduction.
            intro = raw

    for index, line in enumerate(lines):
        marker = _FENCE.match(line) if default_claims else None
        if fence:
            if (
                marker
                and marker[1][0] == fence[0]
                and len(marker[1]) >= len(fence)
                and not marker[2].strip()
            ):
                fence = None
            continue
        if marker:
            flush()
            finish_literals()
            fence = marker[1]
            intro = ""
            header = []
            is_item = False
            continue
        if default_claims and len(line) > MAX_LINE_LENGTH:
            mark_oversized()
            continue
        if _HEADING.fullmatch(line.rstrip()):
            flush()
            finish_literals()
            heading = line.strip()
            if scoped_rejection:
                add(heading)
            intro = ""
            header = []
            is_item = False
        elif line.strip().startswith("|"):
            flush()
            finish_literals()
            is_item = False
            cells = [c.strip() for c in _table_cells(line)]
            if all(re.fullmatch(r"[: -]+", c) for c in cells):
                continue
            next_line = lines[index + 1].strip() if index + 1 < len(lines) else ""
            has_rule = next_line.startswith("|") and all(
                re.fullmatch(r":?-{3,}:?", cell.strip())
                for cell in _table_cells(next_line)
            )
            looks_like_header = not header and any(
                re.fullmatch(
                    r"Key|Flag|Type|Default(?: / Output)?|Allowed values|Outcome|Condition|Exit code|Code|Alias|Canonical level",
                    c,
                    re.I,
                )
                or (default_claims and _OPTION_HEADER.fullmatch(c))
                or (default_claims and _KEY_HEADER.fullmatch(c))
                for c in cells
            )
            if has_rule or looks_like_header:
                header = cells
                if scoped_rejection:
                    add(line.strip())
                continue
            option_columns = {
                i
                for i, label in enumerate(header)
                if default_claims and _OPTION_HEADER.fullmatch(label)
            }
            key_index = 0
            if default_claims:
                key_index = next(
                    (
                        i
                        for i, label in enumerate(header)
                        if _KEY_HEADER.fullmatch(label)
                    ),
                    0,
                )
            default_text = None
            default_indices = [
                i
                for i, label in enumerate(header)
                if re.search(r"\bdefault\b", label, re.I)
            ]
            default_index = next(
                (
                    i
                    for i in default_indices
                    if header[i].strip(" `*_").casefold() == "default"
                ),
                default_indices[0] if default_indices else None,
            )
            if (
                not default_claims
                and default_index is not None
                and default_index < len(cells)
            ):
                key = cells[key_index] + " " if key_index < len(cells) else ""
                default_text = key + header[default_index] + " " + cells[default_index]
            row_header = header
            claim_texts = ()
            if default_claims:
                visible = {
                    i: c.replace("|", r"\|")
                    for i, c in enumerate(cells)
                    if i not in option_columns
                }
                cells = list(visible.values())
                key = visible.get(key_index, "")
                other_cells = [
                    c
                    for i, c in visible.items()
                    if i != key_index and i != default_index
                ]
                if default_index is None:
                    claim_texts = ("| " + " | ".join((key, *other_cells)) + " |",)
                else:
                    default_text = (
                        f"| {key} | Default {visible.get(default_index, '')} |"
                    )
                    claims = [default_text]
                    for cell in other_cells:
                        subject = subject_of(key)
                        for part in re.split(
                            _DEFAULT_SENTENCE_SPLIT + "|" + _DEFAULT_CLAUSE_SPLIT,
                            cell,
                            flags=re.I,
                        ):
                            subject = clause_subject(part) or subject
                            if not target_keys or subject in target_keys:
                                # No closing pipe: a bare cell value is not a claim.
                                claims.append(f"| {key} | {part}")
                    claim_texts = tuple(claims)
                row_header = [
                    label for i, label in enumerate(header) if i not in option_columns
                ]
            row = "| " + " | ".join(cells) + " |"
            raw = " | ".join(row_header) + " : " + row if row_header else row
            candidate = (
                claim_texts[0] if default_claims and default_index is None else None
            )
            add(raw, default_text, claim_texts, candidate=candidate)
        elif not line.strip():
            flush()
            finish_literals()
            intro = ""
            header = []
            is_item = False
        elif _LIST_ITEM.match(line):
            flush()
            is_item = True
            pending = [_LIST_ITEM.sub("", line).strip()]
        else:
            if is_item and line == line.lstrip():
                flush()
                finish_literals()
                is_item = False
                intro = ""
            header = []
            pending.append(line.strip())
    flush()
    finish_literals()
    return units


MAX_FACT_PARAGRAPH = 4096


def _fact_paragraphs(lines: Sequence[str]) -> list[str]:
    """Bound paragraphs and complete list items, with first-block headings."""
    result = []
    pending = []
    heading = ""
    item_indent = None
    fence = None

    def flush():
        nonlocal pending, heading, item_indent
        if pending:
            raw = " ".join((heading, *pending))
            if len(raw) <= MAX_FACT_PARAGRAPH:
                result.append(re.sub(r"\s+", " ", raw).strip())
            heading = ""
        pending = []
        item_indent = None

    for line in lines:
        marker = _FENCE.match(line)
        if fence:
            pending.append(line)
            if (
                marker
                and marker[1][0] == fence[0]
                and len(marker[1]) >= len(fence)
                and not marker[2].strip()
            ):
                fence = None
                flush()
            continue
        if marker:
            flush()
            fence = marker[1]
            pending.append(line)
        elif _HEADING.fullmatch(line.rstrip()):
            flush()
            heading = line.strip()
        elif not line.strip():
            if item_indent is None:
                flush()
            else:
                pending.append(line)
        elif _LIST_ITEM.match(line):
            indent = len(line) - len(line.lstrip())
            if item_indent is not None and indent <= item_indent:
                flush()
            elif item_indent is None and pending:
                flush()
            if item_indent is None:
                item_indent = indent
            pending.append(line)
        else:
            if (
                item_indent is not None
                and len(line) - len(line.lstrip()) <= item_indent
            ):
                flush()
            pending.append(line)
    flush()
    # A heading can introduce an entire first list, including sibling items.
    headings = _headings(lines)
    for index, line in enumerate(lines):
        if line.rstrip() not in headings:
            continue
        start = index + 1
        while start < len(lines) and not lines[start].strip():
            start += 1
        if start == len(lines) or not _LIST_ITEM.match(lines[start]):
            continue
        block = [line]
        for following in lines[start:]:
            if following.strip() and not (
                _LIST_ITEM.match(following) or following[:1].isspace()
            ):
                break
            block.append(following)
        raw = " ".join(block)
        if len(raw) <= MAX_FACT_PARAGRAPH:
            result.append(re.sub(r"\s+", " ", raw).strip())
    return result


_FLAG_LITERAL = (
    rf"(?:{_LONG_FLAG}|`{_LONG_FLAG}`|\"{_LONG_FLAG}\"|'{_LONG_FLAG}'"
    rf"|\*{_LONG_FLAG}\*|\*\*{_LONG_FLAG}\*\*)"
)
_FLAG_LIST = rf"{_FLAG_LITERAL}(?:(?:, (?:(?:and|or) )?| (?:and|or) ){_FLAG_LITERAL})*"
_FLAG_NOUN = (
    r"(?:(?:command[- ]line |cli |long )?(?:flags?|options?|arguments?|switch(?:es)?))"
)
_FLAG_EXAMPLE_INTRO = r"(?:such as|like|including|for example|for instance|e\.g\.),? "
_FLAG_EXAMPLES = (
    rf"(?: {_FLAG_EXAMPLE_INTRO}{_FLAG_LIST}|"
    rf", {_FLAG_EXAMPLE_INTRO}{_FLAG_LIST},?|"
    rf" \((?:{_FLAG_EXAMPLE_INTRO})?{_FLAG_LIST}\)|: {_FLAG_LIST})"
)
_REJECTION_ADJECTIVE = r"(?:unrecognized|unknown|unsupported|invalid|rejected)"
_ACCEPTANCE_ADJECTIVE = r"(?:accepted|supported|recognized|valid)"
_REJECTION_DESCRIPTION = (
    rf"(?:{_REJECTION_ADJECTIVE}(?: {_FLAG_NOUN})?"
    rf"|not (?:an? )?{_ACCEPTANCE_ADJECTIVE}(?: {_FLAG_NOUN})?)"
)
_REJECTED_ARGUMENTS = (
    rf"{_REJECTION_ADJECTIVE} {_FLAG_NOUN}(?:{_FLAG_EXAMPLES}| {_FLAG_LIST})"
)
_FLAG_SUBJECT = (
    rf"(?:(?:the )?(?:{_FLAG_NOUN} )?{_FLAG_LIST}(?: {_FLAG_NOUN})?"
    rf"|(?:(?:the|an?|any) )?(?:{_REJECTED_ARGUMENTS}|{_FLAG_NOUN}{_FLAG_EXAMPLES}))"
)
_NONZERO_EXIT_CODE = (
    r"(?:non[- ]?zero(?: (?:exit )?(?:code|status))?"
    r"|(?:code |status )?(?:[1-9][0-9]*|`[1-9][0-9]*`))"
)
_FLAG_ERROR = (
    r"(?:(?:causes?|raises?|throws?|triggers?|produces?|returns?|results? in|fails? with|exits? with)"
    r" (?:an? )?(?:argument |usage |parse |parser )?errors?|errors?)"
)
_FLAG_ACTOR = r"(?:(?:the )?(?:command|parser|cli|program) )?"
# Require a grammatical link between the flags and the rejection. A keyword
# elsewhere in the sentence could describe a different flag or its values.
# An exit status alone can describe a supported flag's behavior.
_REJECTED_FLAG_SENTENCE = re.compile(
    rf"(?:{_FLAG_EXAMPLE_INTRO})?"
    rf"(?:"
    rf"(?:passing |using |supplying |providing )?{_FLAG_SUBJECT} "
    rf"(?:(?:is|are|will be) (?:{_REJECTION_DESCRIPTION}|an? (?:{_REJECTION_ADJECTIVE} {_FLAG_NOUN}|error))"
    rf"|(?:isn't|aren't|won't be|will not be) {_ACCEPTANCE_ADJECTIVE}"
    rf"|{_FLAG_ERROR})"
    rf"|{_FLAG_SUBJECT}(?::| [—–-]) {_REJECTION_DESCRIPTION}"
    rf"|(?:(?:an?|any) )?{_REJECTED_ARGUMENTS}"
    rf"|{_REJECTION_ADJECTIVE} {_FLAG_NOUN} include {_FLAG_LIST}"
    rf"|{_FLAG_ACTOR}(?:rejects?|(?:does not|doesn't|never|won't) (?:accept|support|recognize)) {_FLAG_SUBJECT}"
    rf"|{_FLAG_ACTOR}{_FLAG_ERROR} (?:on|for|with|when (?:passed|given)) {_FLAG_SUBJECT}"
    rf"|(?:(?:if|when) (?:(?:you )?(?:pass|use|supply)|passed|given)|with)"
    rf" {_FLAG_SUBJECT}, {_FLAG_ACTOR}{_FLAG_ERROR}"
    rf")"
    rf"(?: and {_FLAG_ERROR})?"
    rf"(?: by (?:the (?:parser|command|cli)|argparse)| at parse time"
    rf"| with (?:an? )?error| \((?:exit )?{_NONZERO_EXIT_CODE}\))?[.!]?",
    re.I,
)
_INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`)(.*?)(?<!`)\1(?!`)")


def _split_flag_sentences(lines: list[str]) -> list[str]:
    def inline_code(match):
        literal = match[2].strip()
        # Keep literal flag names and words such as an exit status. A command
        # or expression in code cannot supply part of a prose rejection claim.
        if re.fullmatch(r"[\w-]+", literal):
            return f"`{literal}`"
        return "\ufffc"

    prose = _INLINE_CODE.sub(inline_code, " ".join(lines))
    return re.split(_DEFAULT_SENTENCE_SPLIT + r"|;\s+", prose, flags=re.I)


def _flag_prose_sentences(lines: Sequence[str]) -> Iterator[str]:
    """Join wrapped prose within each paragraph or list item."""
    pending = []
    item_indent = 0
    fence = None
    for line in lines:
        stripped = line.lstrip()
        indent = len(line[: len(line) - len(stripped)].expandtabs(4))
        # Blank lines can separate paragraphs inside a loose list item.
        if stripped and not fence and indent < item_indent:
            item_indent = 0
        outside_indent = indent >= item_indent + 4
        indented_code = not pending and outside_indent
        item = None if fence or indented_code else _LIST_ITEM.match(line)
        content = line[item.end() :] if item else stripped
        marker = None if outside_indent else _FENCE.match(content)
        if fence:
            if (
                marker
                and marker[1][0] == fence[0]
                and len(marker[1]) >= len(fence)
                and not marker[2].strip()
            ):
                fence = None
                if indent < item_indent:
                    item_indent = 0
            continue
        underline = (
            not item and not outside_indent and re.fullmatch(r"=+|-+", content.rstrip())
        )
        if underline:
            # A Setext underline makes the preceding text a heading.
            pending.clear()
        outside_prose = (
            marker
            or indented_code
            or not content.strip()
            or _HEADING.fullmatch(content.rstrip())
            or underline
            or "|" in content
            or re.match(r"(?:[*_]*usage[*_]*\s*:|\$\s)", content, re.I)
        )
        if outside_prose or item:
            yield from _split_flag_sentences(pending)
            pending.clear()
        if item:
            item_indent = len(line[: item.end()].expandtabs(4))
        if marker:
            fence = marker[1]
        if outside_prose:
            continue
        pending.append(content.strip())
    yield from _split_flag_sentences(pending)


def _rejected(spec, candidate, patterns, options):
    subjects = spec.get("reject_subject", patterns[:1])
    # Self-scoped reject patterns can follow the subject across clauses.
    if not subjects:
        return any(re.search(p, candidate, options) for p in spec.get("reject", ()))
    # Negative statements about a different subject cannot veto a paragraph.
    for clause in re.split(r"(?<=[.!?;])\s+", candidate):
        if any(re.search(p, clause, options) for p in spec.get("reject", ())):
            if all(re.search(p, clause, options) for p in subjects):
                return True
    return False


def rejects_default_claim(spec, units):
    """Check self-scoped vetoes across the document's default claim units."""
    for unit in units:
        if unit.oversized or any(
            re.search(pattern, text, re.MULTILINE | re.IGNORECASE)
            for text in unit.claim_texts
            for pattern in spec.get("reject", ())
        ):
            return True
    return False


def _matches_fact(spec, windows, units, paragraphs, options):
    if isinstance(spec, Mapping):
        patterns = spec["patterns"]
        scope = spec.get("scope", "unit")
        if scope not in ("unit", "paragraph", "section"):
            raise ValueError("unknown fact scope")
        candidates = (
            [
                (
                    u.default_text
                    if spec.get("default_column") and u.default_text is not None
                    else u.text,
                    u.text
                    if (
                        spec.get("default_column")
                        and u.default_text is not None
                        and u.default_text != u.text
                        and not spec.get("reject_subject", True)
                    )
                    else None,
                )
                for u in units
            ]
            if scope == "unit"
            else [(p, None) for p in paragraphs]
            if scope == "paragraph"
            else [(w, None) for w in windows]
        )
        rejected = spec.get("reject", ())
        if spec.get("default_claims"):
            if rejects_default_claim(spec, units):
                return False
            rejected = ()
    else:
        patterns = spec
        candidates = [(w, None) for w in windows]
        rejected = ()
    if not patterns or isinstance(patterns, str):
        raise ValueError("fact requires a nonempty regex sequence")
    return any(
        all(re.search(p, unit, options) for p in patterns)
        and not (
            rejected
            and (
                _rejected(spec, unit, patterns, options)
                or (
                    full_unit is not None
                    and _rejected(spec, full_unit, patterns, options)
                )
            )
        )
        for unit, full_unit in candidates
    )


def checks(
    text: str | None,
    *,
    required_facts: Mapping[str, Sequence[str] | Mapping[str, Any]],
    forbidden_claims: Mapping[str, Sequence[str]],
    known_flags: Sequence[str] = (),
    flag_abbreviations: bool = False,
    rejected_flag_examples: bool = False,
    known_config_keys: Sequence[str] = (),
    preserved_headings: Sequence[str] = (),
    non_config_literals: Sequence[str] = (),
    config_key_prefixes: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """Return required gv.check-compatible records; all regexes in a fact must match.

    Each forbidden regex independently rejects a stale claim. Empty fact sets
    are authoring errors, not vacuously satisfied facts. Missing capture fails
    even for an otherwise empty contract.
    Enable flag_abbreviations for parsers that accept unique long-flag prefixes.
    Enable rejected_flag_examples for parsers that reject unknown flags.
    """
    records = []

    def record(name, ok, reason):
        records.append(
            dict(name=name, ok=bool(ok), reason=None if ok else reason, required=True)
        )

    record("document_captured", text is not None, "document was not captured")
    text = text or ""
    # Use the same newline boundary as the task regexes: other Unicode line
    # separators must not let a single regex input bypass the length limit.
    lines = text.split("\n")
    shape_ok = all(len(line) <= MAX_LINE_LENGTH for line in lines)
    record(
        "document_shape",
        shape_ok,
        f"document line exceeds {MAX_LINE_LENGTH} characters",
    )
    if not shape_ok:
        # Reject before running any task regex, so stuffing is a failed check,
        # never a verifier timeout. Task patterns must also avoid chained wildcards.
        return records
    windows = _fact_windows(lines)
    units = _fact_units(lines, known_config_keys, known_flags)
    paragraphs = _fact_paragraphs(lines)
    options = re.MULTILINE | re.IGNORECASE
    default_claim_units = None
    list_windows = None
    for name, patterns in required_facts.items():
        fact_units = units
        fact_windows = windows
        if isinstance(patterns, Mapping) and patterns.get("preserve_list_boundaries"):
            if list_windows is None:
                list_windows = _fact_windows(lines, preserve_list_boundaries=True)
            fact_windows = list_windows
        if isinstance(patterns, Mapping) and patterns.get("default_claims"):
            if default_claim_units is None:
                default_claim_units = _fact_units(
                    lines, known_config_keys, known_flags, default_claims=True
                )
            fact_units = default_claim_units
        record(
            f"fact:{name}",
            _matches_fact(patterns, fact_windows, fact_units, paragraphs, options),
            f"missing fact: {name}",
        )
    for name, patterns in forbidden_claims.items():
        if not patterns or isinstance(patterns, str):
            raise ValueError(
                f"forbidden claim {name} requires a nonempty regex sequence"
            )
        record(
            f"stale:{name}",
            not any(re.search(p, text, options) for p in patterns),
            f"stale claim: {name}",
        )
    declared_flags = set(known_flags)
    flag_mentions = _FLAG.findall(text)
    flags = set(flag_mentions) - declared_flags - {"--help", "-h"}
    if flag_abbreviations:
        declared_flags.add("--help")
        flags = {
            flag
            for flag in flags
            if sum(known.startswith(flag) for known in declared_flags) != 1
        }
    accepted_rejections = set()
    if rejected_flag_examples and flag_mentions:
        # Compare with the original text so every mention must qualify,
        # including occurrences omitted from the prose candidates.
        rejected_mentions = Counter(
            flag
            for sentence in _flag_prose_sentences(lines)
            if len(sentence) <= MAX_FACT_UNIT
            and _REJECTED_FLAG_SENTENCE.fullmatch(" ".join(sentence.split()))
            for flag in _FLAG.findall(sentence)
        )
        accepted_rejections = rejected_mentions.keys() - flags
        flags.intersection_update(Counter(flag_mentions) - rejected_mentions)
    flag_errors = []
    if flags:
        flag_errors.append("unknown flags: " + ", ".join(sorted(flags)))
    if accepted_rejections:
        flag_errors.append(
            "accepted flags described as rejected: "
            + ", ".join(sorted(accepted_rejections))
        )
    prefixes = tuple(
        config_key_prefixes
        if config_key_prefixes is not None
        else {key.split(".", 1)[0] + "." for key in known_config_keys}
    )
    keys = sorted(
        key
        for key in set(_KEY.findall(text))
        - set(known_config_keys)
        - set(non_config_literals)
        - _TASK_FILENAMES
        if key.startswith(prefixes)
        and not all(len(segment) == 1 for segment in key.split("."))
    )
    record("known_flags", not flag_errors, "; ".join(flag_errors))
    record("known_config_keys", not keys, "unknown config keys: " + ", ".join(keys))
    headings = _headings(lines)
    for heading in preserved_headings:
        record(
            f"heading:{heading}",
            heading in headings,
            f"missing unchanged heading: {heading}",
        )
    return records


def check_document(gv, text: str | None, **contract) -> None:
    """Record all checks through the verifier runtime; caller emits the verdict."""
    for item in checks(text, **contract):
        gv.check(**item)


def verify_captured_document(gv, path: str, **contract) -> None:
    """Run the deterministic checks and give the host the fact definitions."""
    check_document(gv, gv.workspace_text(path), **contract)
    facts = {}
    for name, spec in contract["required_facts"].items():
        if not isinstance(spec, Mapping) or not spec.get("statement"):
            continue
        fact = {"statement": spec["statement"], "reject": spec.get("reject", ())}
        if spec.get("preserve_list_boundaries"):
            fact["preserve_list_boundaries"] = True
        if spec.get("default_claims"):
            fact["default_claims"] = True
        if "reject_unit_requires" in spec:
            fact["reject_unit_requires"] = spec["reject_unit_requires"]
        if "default_claims" in fact or "reject_unit_requires" in fact:
            fact["known_config_keys"] = contract.get("known_config_keys", ())
            fact["known_flags"] = contract.get("known_flags", ())
        facts[name] = fact
    gv.passed(fact_appeal={"path": path, "facts": facts})
