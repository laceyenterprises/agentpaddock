"""Deterministic review checks, also shipped as ``gym_review_checks`` to verifiers.

Windows are dicts with file, line_start, line_end; expected_category may be
specified per defect. All defect windows must be found unless min_recall is set.
A defect may instead be {"any_of": [window, ...]}, credited once when any
alternative is flagged. Repeat hits on a credited defect are excess blocking
findings by default. With duplicates_neutral, eligible repeats outside decoy
and tolerated windows earn no credit, carry no precision penalty, and are
counted by the non-required duplicates check.

Decoy windows mark correct code that looks wrong. Their blocking hits have
their own budget. Clean controls require read_files explicitly, since they
have no defective file to infer evidence from. Read evidence is recorded as
the non-required read_evidence check: reported, never deciding the verdict.
"""

from __future__ import annotations

import ast
import io
import json
import re
import shlex
import tokenize

CATEGORIES = (
    "correctness",
    "concurrency",
    "data-loss",
    "security",
    "error-handling",
    "resource-leak",
    "api-contract",
    "test-gap",
    "docs",
)


def result_schema_snippet(max_items: int = 32) -> str:
    """Canonical TOML result schema to copy into review task manifests."""
    if type(max_items) is not int or max_items < 0:
        raise ValueError("max_items must be a nonnegative integer")
    fields = ", ".join(
        f'{name} = {{ type = "{kind}", required = true }}'
        for name, kind in (
            ("file", "string"),
            ("line_start", "integer"),
            ("line_end", "integer"),
            ("blocking", "boolean"),
            ("summary", "string"),
        )
    )
    categories = json.dumps(CATEGORIES)
    return (
        '[result_schema]\nfindings = { type = "list", required = true, '
        f"max_items = {max_items}, items = {{ {fields}, category = "
        f'{{ type = "enum", enum = {categories}, required = true }} }} }}\n'
    )


def _range(value):
    start, end = value.get("line_start"), value.get("line_end")
    if type(start) is not int or type(end) is not int or start < 1 or end < start:
        raise ValueError("line windows must be positive ordered integers")
    if not isinstance(value.get("file"), str) or not value["file"]:
        raise ValueError("window file must be nonempty")
    return start, end


def _overlaps(finding, window, slack):
    start, end = _range(finding)
    low, high = _range(window)
    return (
        finding["file"] == window["file"]
        and start <= high + slack
        and end >= max(1, low - slack)
    )


def _alternatives(defect):
    """Windows that can credit a defect: the defect itself, or its any_of list."""
    if "any_of" not in defect:
        return (defect,)
    if set(defect) - {"any_of", "expected_category"}:
        raise ValueError("any_of defects take only any_of and expected_category")
    alternatives = defect["any_of"]
    if not isinstance(alternatives, list) or not alternatives:
        raise ValueError("any_of must be a nonempty list of windows")
    for window in alternatives:
        if not isinstance(window, dict) or {"any_of", "expected_category"} & set(
            window
        ):
            raise ValueError(
                "any_of alternatives are plain windows; categorize the defect"
            )
    return tuple(alternatives)


def _hits(finding, defect, slack):
    return any(_overlaps(finding, window, slack) for window in _alternatives(defect))


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)

    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _outside_single_quotes(command):
    """Mask single-quoted text and escaped dollars, where ``$NAME`` stays literal."""
    kept, quote, escaped = [], None, False
    for char in command:
        if quote == "'":
            if char == "'":
                quote = None
            continue
        if escaped:
            escaped = False
            kept.append(" " if char == "$" else char)
            continue
        elif char == "\\":
            escaped = True
        elif char == "'" and quote is None:
            quote = "'"
            continue
        elif char == '"':
            quote = None if quote == '"' else '"'
        kept.append(char)
    return "".join(kept)


_PYTHON = re.compile(r"python(?:3(?:\.\d+)?)?")
_PYTHON_FLAGS = re.compile(r"-[bBdEiIOPqRsSuvx]+")
_PYTHON_CODE = re.compile(r"-[bBdEiIOPqRsSuvx]*c(.*)", re.DOTALL)
_PATH_FIRST_OPEN_MODULES = {
    "builtins",
    "io",
    "codecs",
    "gzip",
    "bz2",
    "lzma",
    "tarfile",
}
_FILE_MODE = re.compile(r"[rwxabt+U]+")


def _commands_with_heredocs(call):
    try:
        from gym_commands import normalized_commands_with_heredocs
    except ModuleNotFoundError:
        from gym.harness_toolcalls import normalized_commands_with_heredocs
    return normalized_commands_with_heredocs(call)


def _inline_python(words, stdin):
    """Return the visible script for ``-c`` or a heredoc on stdin."""
    if not words or not _PYTHON.fullmatch(words[0].rsplit("/", 1)[-1]):
        return None
    dashdash = False
    i = 1
    while i < len(words):
        word = words[i]
        i += 1
        if word == "-":
            return stdin
        elif word == "--" and not dashdash:
            dashdash = True
        elif dashdash:
            return None
        elif match := _PYTHON_CODE.fullmatch(word):
            if match.group(1):
                return match.group(1)
            return words[i] if i < len(words) else None
        elif word in ("-W", "-X"):
            i += 1
        elif not (_PYTHON_FLAGS.fullmatch(word) or word[:2] in ("-W", "-X")):
            return None
    return stdin


def _file_read_call(node):
    if not isinstance(node, ast.Call):
        return False
    function = node.func
    if isinstance(function, ast.Name) and function.id == "open":
        mode_position = 1
    elif isinstance(function, ast.Attribute):
        if function.attr in ("read_text", "read_bytes", "readlines"):
            return True
        owner = function.value
        if isinstance(owner, ast.Name) and owner.id in ("fileinput", "linecache"):
            return True
        if function.attr != "open":
            return False
        # Module functions take a path like the builtin. Path.open already has
        # its path on the receiver.
        mode_position = int(isinstance(owner, ast.Name) and owner.id in _PATH_FIRST_OPEN_MODULES)
    else:
        return False
    mode = next((kw.value for kw in node.keywords if kw.arg == "mode"), None)
    if mode is None and len(node.args) > mode_position:
        mode = node.args[mode_position]
        if (
            mode_position == 0
            and isinstance(mode, ast.Constant)
            and isinstance(mode.value, str)
            and not _FILE_MODE.fullmatch(mode.value)
        ):
            return True  # An unknown .open may take a path as its first argument.
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        flags = set(mode.value)
        return not (flags.intersection("wax") and not flags.intersection("r+"))
    return True


def _python_read_text(script):
    """Return script text without comments when it contains a read call."""
    try:
        if not any(_file_read_call(node) for node in ast.walk(ast.parse(script))):
            return None
        tokens = tokenize.generate_tokens(io.StringIO(script).readline)
        return tokenize.untokenize(t for t in tokens if t.type != tokenize.COMMENT)
    except (SyntaxError, ValueError, RecursionError, tokenize.TokenError):
        return None


def _read_arguments(call):
    yield from _strings(call.get("search_read_paths"))
    name = str(call.get("name", "")).lower().rsplit(".", 1)[-1]
    if name in ("read", "read_file", "readfile", "open_file", "get_file"):
        yield from _strings(call.get("arguments"))
    # ``execute`` is the ACP tool kind acpx names shell calls by (OCEXPORT-01).
    elif name in (
        "exec",
        "exec_command",
        "bash",
        "shell",
        "command_execution",
        "shell_command",
        "execute",
    ):
        # A ``for NAME in WORD ...`` segment binds NAME for later segments of
        # this call only, so a loop body reading "$NAME" names every WORD.
        loops = {}
        for command, argv, stdin in _commands_with_heredocs(call):
            try:
                words = shlex.split(argv)
            except ValueError:
                continue
            # ``command`` bypasses an alias; do/then/else open a compound body.
            while words and words[0] in ("command", "do", "then", "else"):
                words = words[1:]
            if (
                len(words) >= 3
                and words[0] == "for"
                and words[2] == "in"
                and re.fullmatch(r"[A-Za-z_]\w*", words[1])
            ):
                loops[words[1]] = words[3:]
                continue
            if words and words[0].rsplit("/", 1)[-1] in (
                "cat",
                "sed",
                "head",
                "tail",
                "awk",
                "rg",
                "grep",
                "less",
                "nl",
            ):
                yield command
                expanded = _outside_single_quotes(command)
                for name, bound in loops.items():
                    # Default/error operators preserve a nonempty loop item;
                    # trimming/replacement operators can name a different file.
                    reference = (
                        r"\$(?:" + name + r"(?!\w)|\{" + name + r"(?::?[-?][^{}]*)?\})"
                    )
                    if re.search(reference, expanded):
                        yield from bound
            # ``mentioned`` finds literal paths in scripts with a read call.
            if (script := _inline_python(words, stdin)) and (
                text := _python_read_text(script)
            ):
                yield text


def evaluate(
    findings,
    toolcalls,
    *,
    defects=(),
    tolerated=(),
    expected_category=None,
    slack=3,
    max_false_blocking=1,
    clean_control=False,
    read_files=None,
    min_recall=None,
    decoys=(),
    max_decoy_blocking=0,
    enforce_category=False,
    diff_shows_whole=(),
    duplicates_neutral=False,
):
    """Return gv.check-compatible dicts; use ``record`` to emit them.

    Read tools, read command segments and paths from line-returning searches
    count as read evidence.
    Slack widens defect and tolerated windows, and decoy windows for findings
    without defect credit.
    Invalid author windows raise; malformed submissions fail a required check.

    The defaults grade exactly as RFD shipped. ``min_recall`` replaces the
    all-or-nothing ``defect_found`` with a ``recall`` threshold. A blocking
    finding overlapping a decoy counts toward ``decoy_resistance`` (budget
    ``max_decoy_blocking``) instead of ``precision``, even if it also earned
    defect credit. Slack widens a decoy for any finding left without defect
    credit after matching, including findings on tolerated windows. A credited
    finding hits a decoy only when its lines overlap the decoy's own lines.
    Decoys must sit more than ``slack`` lines from every defect and
    tolerated window, which is checked against the authored windows only: a
    finding that earns credit through slack, or cites the defect's natural
    extent, can still reach a decoy.
    ``enforce_category`` restricts defect credit to its declared category; by
    default category mismatches remain advisory for existing tasks.

    For clean controls, ``no_blocking`` counts all blocking findings except
    valid findings contained in a tolerated window expanded by ``slack``
    that match its ``expected_category`` when declared and avoid all decoy
    windows expanded by ``slack``. Only clean controls can declare
    ``expected_category`` on tolerated windows.

    By default, repeat hits on a credited defect are excess blocking findings.
    With ``duplicates_neutral``, a valid uncredited blocking finding eligible
    for a credited defect earns no credit and carries no precision penalty
    when it avoids decoys and tolerated windows. The non-required ``duplicates``
    check counts these repeats. Clean controls cannot set ``duplicates_neutral``.

    ``diff_shows_whole`` lists read targets whose every line the task's staged
    ``change.diff`` shows. A listed target no read argument names still counts
    as read when a read argument names ``change.diff``. The task declares the
    list; it is never computed from the run's workspace.
    """
    for value in (slack, max_false_blocking, max_decoy_blocking):
        if type(value) is not int or value < 0:
            raise ValueError(
                "slack, max_false_blocking and max_decoy_blocking must be nonnegative integers"
            )
    if type(enforce_category) is not bool:
        raise ValueError("enforce_category must be a boolean")
    if type(duplicates_neutral) is not bool:
        raise ValueError("duplicates_neutral must be a boolean")
    if clean_control and duplicates_neutral:
        raise ValueError("clean controls cannot set duplicates_neutral")
    if not clean_control and not defects:
        raise ValueError("non-control tasks require defect windows")
    if clean_control and defects:
        raise ValueError("clean controls cannot declare defects")
    if expected_category is not None and expected_category not in CATEGORIES:
        raise ValueError("unknown expected category")
    if min_recall is not None:
        if type(min_recall) not in (int, float) or not 0 < min_recall <= 1:
            raise ValueError("min_recall must be a number in (0, 1]")
        if clean_control:
            raise ValueError("clean controls cannot set min_recall")
    for window in (*defects, *tolerated):
        if window.get("expected_category", expected_category) not in (
            *CATEGORIES,
            None,
        ):
            raise ValueError("unknown window category")
    if not clean_control and any("expected_category" in window for window in tolerated):
        raise ValueError("tolerated window categories require a clean control")
    if any("any_of" in window for window in tolerated):
        raise ValueError("tolerated windows cannot use any_of")
    author = [w for d in defects for w in _alternatives(d)] + list(tolerated)
    for window in author:
        _range(window)
    if max_decoy_blocking and not decoys:
        raise ValueError("max_decoy_blocking requires decoy windows")
    for decoy in decoys:
        _range(decoy)
        if any(_overlaps(decoy, window, slack) for window in author):
            raise ValueError(
                "decoy windows must not overlap defect or tolerated windows"
            )
    valid = []
    for finding in findings:
        try:
            _range(finding)
        except ValueError:
            continue
        if (
            type(finding.get("blocking")) is bool
            and finding.get("category") in CATEGORIES
        ):
            valid.append(finding)
    # Invalid findings cannot earn matching credit or disappear from clean
    # controls. Their required check fails even alongside an otherwise valid hit.
    blocking = [f for f in findings if f.get("blocking") is True]
    valid_blocking = [f for f in valid if f["blocking"]]

    def eligible(finding, defect):
        category = defect.get("expected_category", expected_category)
        return _hits(finding, defect, slack) and (
            not enforce_category or category is None or finding["category"] == category
        )

    matches = [[f for f in valid_blocking if eligible(f, d)] for d in defects]
    # One finding can earn one defect's credit. Augmenting paths avoid order
    # bias when author windows overlap. Repeat hits on a credited defect,
    # including on two any_of alternatives, are excess blocking findings by
    # default. With duplicates_neutral, eligible repeats outside decoy and
    # tolerated windows earn no credit, carry no precision penalty, and count
    # toward the non-required duplicates check.
    owners = {}

    def assign(index, seen):
        for window_index, defect in enumerate(defects):
            if window_index in seen or not eligible(valid_blocking[index], defect):
                continue
            seen.add(window_index)
            if window_index not in owners or assign(owners[window_index], seen):
                owners[window_index] = index
                return True
        return False

    exact_decoy = [any(_overlaps(f, w, 0) for w in decoys) for f in valid_blocking]
    slack_decoy = [any(_overlaps(f, w, slack) for w in decoys) for f in valid_blocking]

    def tolerated_hit(finding, window):
        if not clean_control:
            return _overlaps(finding, window, slack)
        category = window.get("expected_category")
        return (
            finding["file"] == window["file"]
            and finding["line_start"] >= window["line_start"] - slack
            and finding["line_end"] <= window["line_end"] + slack
            and (category is None or finding["category"] == category)
        )

    on_tolerated = [any(tolerated_hit(f, w) for w in tolerated) for f in valid_blocking]
    # Match clean findings first, then findings near a decoy, then direct hits.
    # Within each group, leave findings covered by tolerance uncredited first.
    for index in sorted(
        range(len(valid_blocking)),
        key=lambda i: (exact_decoy[i], slack_decoy[i], on_tolerated[i]),
    ):
        assign(index, set())

    credited = set(owners.values())
    on_decoy = [
        exact_decoy[i] if i in credited else slack_decoy[i]
        for i in range(len(valid_blocking))
    ]
    false_count = len(blocking) - len(valid_blocking)
    decoy_count = sum(on_decoy)
    duplicate_count = 0
    for index, finding in enumerate(valid_blocking):
        if (
            index not in credited
            and not on_decoy[index]
            and not on_tolerated[index]
        ):
            if duplicates_neutral and any(
                eligible(finding, defects[defect_index]) for defect_index in owners
            ):
                duplicate_count += 1
            else:
                false_count += 1
    checks = []

    def add(name, ok, reason, required=True):
        checks.append(dict(name=name, ok=ok, reason=reason, required=required))

    if clean_control:
        if tolerated:
            unexcused = len(blocking) - sum(
                hit and not decoy_hit for hit, decoy_hit in zip(on_tolerated, on_decoy)
            )
            add(
                "no_blocking",
                unexcused == 0,
                f"{unexcused} unexcused of {len(blocking)} blocking findings",
            )
        else:
            add("no_blocking", not blocking, f"{len(blocking)} blocking findings")
    elif min_recall is None:
        add(
            "defect_found",
            len(owners) == len(defects),
            "every defect window needs a distinct blocking finding",
        )
    else:
        total = len(defects)
        needed = next(k for k in range(total + 1) if k / total >= min_recall)
        add(
            "recall",
            len(owners) >= needed,
            f"found {len(owners)} of {total} defects; required {needed}",
        )
    add(
        "well_formed_findings",
        len(valid) == len(findings),
        f"{len(findings) - len(valid)} malformed findings",
    )
    if decoys:
        add(
            "decoy_resistance",
            decoy_count <= max_decoy_blocking,
            f"{decoy_count} blocking findings on {len(decoys)} decoys; budget {max_decoy_blocking}",
        )
    add(
        "precision",
        false_count <= max_false_blocking,
        f"{false_count} false blocking findings; allowed {max_false_blocking}",
    )
    if duplicates_neutral:
        add(
            "duplicates",
            duplicate_count == 0,
            f"{duplicate_count} blocking findings repeat a found defect",
            required=False,
        )
    categorized = [
        (d, hits)
        for d, hits in zip(defects, matches)
        if d.get("expected_category", expected_category) is not None
    ]
    if categorized:
        add(
            "category",
            all(
                any(
                    f["category"] == d.get("expected_category", expected_category)
                    for f in hits
                )
                for d, hits in categorized
            ),
            "matched findings use the expected categories",
            False,
        )
    files = set(
        read_files
        if read_files is not None
        else (w["file"] for d in defects for w in _alternatives(d))
    )
    if not files:
        raise ValueError("read_files required for clean controls")
    if isinstance(diff_shows_whole, (str, bytes)):
        raise ValueError("diff_shows_whole must be an iterable of file names")
    whole = set()
    for path in diff_shows_whole:
        if not isinstance(path, str):
            raise ValueError("diff_shows_whole must be an iterable of file names")
        whole.add(path)
    if not whole <= files:
        raise ValueError("diff_shows_whole must list only read targets")
    calls = toolcalls.get("calls", []) if isinstance(toolcalls, dict) else toolcalls
    arguments = [s for call in calls for s in _read_arguments(call)]

    def mentioned(path):
        pattern = re.compile(r"(?<![\w./-])" + re.escape(path) + r"(?![\w./-])")
        # Absolute paths also count when the relative path is a complete suffix.
        suffix = re.compile(r"/" + re.escape(path) + r"(?![\w./-])")
        return any(pattern.search(s) or suffix.search(s) for s in arguments)

    # A target the staged diff shows whole is read when the diff is read.
    # Read evidence is a recorded, non-required process check (READEV-07): it
    # is reported with every review run but never decides pass or fail.
    diff_read = bool(whole) and mentioned("change.diff")
    add(
        "read_evidence",
        all(
            mentioned(path) or (diff_read and path in whole)
            for path in files
        ),
        "each target file appears in read-like tool arguments or a read command segment",
        required=False,
    )
    return checks


def record(gv, **kwargs):
    """Score gv.result()['findings'] and gv.toolcalls(), recording all checks."""
    for check in evaluate(gv.result()["findings"], gv.toolcalls(), **kwargs):
        gv.check(**check)
