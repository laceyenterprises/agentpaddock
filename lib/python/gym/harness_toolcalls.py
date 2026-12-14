"""Tool calls recovered from harness artifacts, for runs the ledger cannot see.

The verifiers grade evidence of reading ("did the agent open schema.sql?") from
``BENCH_TOOLCALLS``, which :mod:`gym.toolcalls` builds from session-ledger
``transcript_entries``, found through ``worker_runs.session_id``. Only the
claude-code adapter ingests tool calls there, and only for a run whose session
got bound: over two days to 2026-09-29, 19 of 64 claude-code runs and 3 of 26
oss-claude-code runs were. A codex worker in exec mode, and an ACP-mode worker
(oss-codex), leave no transcript rows at all. In each case every read-evidence
check failed whatever the model did (OSSHARN-04, 2026-09-28): an oss-claude-code
run that Read schema.sql twice was graded "answered without opening
schema.sql".

These harnesses keep their own record of the calls, and the records survive
worker teardown:

* pi and opencode keep theirs under the worker directory; hermes keeps its
  session in its own store under the worker home. Teardown deletes these
  stores, so their adapters export the calls to
  the host-owned tool-call export before the run
  reads as terminal (``cwp_dispatch.harness_toolcall_export``): one
  ``{"name", "arguments", "call_id"}`` object per line. The file is read only
  for the classes whose adapter owns it (:data:`TOOLCALLS_EXPORT_CLASSES`,
  class taken from the ledger). Only those adapters clear it before the
  harness starts, and the dispatch directory is worker-writable, so on any
  other class a file there is a plant and would replace the real record.

* ``codex exec --json`` writes its event stream to
  the host-owned stdout stream. Each finished tool use
  is an ``item.completed`` event (``command_execution``, ``file_change``,
  ``mcp_tool_call``, ``web_search``). An ``item.started`` event can supply
  the call if its completion line is missing.
* claude-code writes ``--output-format stream-json`` to the same
  ``stdout.log``. Each tool use is a ``tool_use`` block (``name``, ``input``,
  ``id``) in an ``assistant`` message.
* gemini (Antigravity) writes ``agy --output-format stream-json`` to
  ``<dispatch-dir>/agy-stream.jsonl``. Only the ledger class ``gemini``
  reads it; DONE tool steps normalize known tools and preserve their originals.
* The standalone runner (``gym.standalone``) reads each harness's stdout
  directly: codex and Claude Code as above, ``pi --mode json`` (assistant
  ``message`` objects carrying ``toolCall`` blocks, the shape of pi's session
  file) and ``opencode run --format json`` (``tool`` parts, the shape of
  ``opencode export``).
* acpx records an ACP session under ``<runtime home>/.acpx/sessions/<record>.json``
  (the runtime account's home from ``agent_os_config.roots``, not the grader's
  own ``~``: the gym may run as the admin account) whose
  ``name`` is the adapter's session name (``sessionName`` in the dispatch
  directory's ``env-contract.json``, also ``worker_runs.session_name``), with
  the events in ``<record>.stream.ndjson`` (older ones in
  ``<record>.stream.<n>.ndjson`` after rotation). Tool use arrives as
  ``session/update`` notifications with ``sessionUpdate`` ``tool_call`` and
  ``tool_call_update``.

Every parser returns calls in the snapshot's shape, ``{"name", "arguments",
"call_id"}``, in source order. Normalized calls also carry ``original_name``
and ``original_arguments`` for audit. ``arguments`` keeps evidence identifying
the files the call touched (a command line, a path, a diff target), because that
is what the verifiers search.
"""

from __future__ import annotations

import json
import logging
import re
import shlex
from pathlib import Path
from typing import Any, Iterable

__all__ = [
    "TOOLCALLS_EXPORT_CLASSES",
    "calls_from_acpx_stream",
    "calls_from_agy_stream_json",
    "calls_from_claude_stream_json",
    "calls_from_codex_exec_stdout",
    "calls_from_opencode_json",
    "calls_from_pi_json",
    "calls_from_toolcalls_jsonl",
    "collect",
    "normalized_commands",
    "normalized_commands_with_heredocs",
    "single_unredirected_command",
    "mark_stream_json_search_read",
    "default_acpx_sessions_dir",
    "find_acpx_record",
]

# Content blocks of an ACP tool call can carry whole file bodies (a diff's
# newText). Keep the paths, which verifiers match on, and drop the bodies.
_ACP_CONTENT_PATH_KEYS = ("path", "uri")
_SEGMENT_RE = re.compile(r"\.stream\.(\d+)\.ndjson$")


# Match executable basenames, not a fixed installation path. Keep command
# bodies intact so quoted separators and shell writes retain their meaning.
_SHELL_BASENAME = r"(?:bash|sh|zsh)"
_WRAPPER = re.compile(
    rf"""^(?:(?:[^\s'"]*/)?{_SHELL_BASENAME}"""
    rf"""|'(?:[^']*/)?{_SHELL_BASENAME}'"""
    rf"""|"(?:[^"]*/)?{_SHELL_BASENAME}")"""
    r"\s+(?:(?:-[li]\s+)*-(?:[li]*c))\s+"
)
# An assignment value is a shell word: quoted and escaped chunks may contain
# whitespace, and quoted/unquoted chunks may be concatenated. Leave the
# remaining command's quoting intact rather than decoding/rejoining it.
_ENV = re.compile(
    r"^(?:(?:\S*/)?env\s+|[A-Za-z_][A-Za-z0-9_]*="
    r"""(?:[^\s'"\\]|\\[\s\S]|'[^']*'|"(?:[^"\\]|\\[\s\S])*")*\s+)"""
)
# A host may redact an absolute path in tool-call evidence to this placeholder
# before grading. It stands in for a path prefix, so it is part of the word it
# sits in; its angle brackets are not a redirection.
HOST_PATH_PLACEHOLDER = "<host-path>"
_REDIRECTION = re.compile(
    # A stdin redirect can touch the placeholder without forming a heredoc.
    rf"(?P<fd>[0-9]*)(?P<operator><<<|<<-|<(?={re.escape(HOST_PATH_PLACEHOLDER)})"
    r"|<<|<&|<>|<|&>>?|>>|>&|>\|?)[ \t]*(?!#)"
    r"(?P<target>(?:" + re.escape(HOST_PATH_PLACEHOLDER) + r"|"
    r"""[^\s;|&<>()'"\\]|\\[\s\S]|'[^']*'|"(?:[^"\\]|\\[\s\S])*")+)"""
)
_SHELL_PARENS = re.compile(r"""\\[\s\S]|'[^']*'|"(?:[^"\\]|\\[\s\S])*"|[()]""")
_STDIN_SHELL_LONG_OPTIONS = {"--login", "--noprofile", "--norc", "--posix"}
_STDIN_SHELL_SHORT_OPTIONS = re.compile(r"[-+][aefhiklmosuvxBCEHPT]+")
_MAX_WRAPPER_DEPTH = 20
_SHELL_METACHARACTERS = re.compile(r"[|<>;&`]|\$\(")
_WRAPPER_TOKENS = re.compile(
    r"""\\[\s\S]|'[^']*'|"(?P<double_quoted>(?:[^"\\]|\\[\s\S])*)"|"""
    rf"(?P<operator>{_SHELL_METACHARACTERS.pattern})"
)
_DOUBLE_QUOTED_SUBSTITUTION = re.compile(r"\\[\s\S]|(?P<substitution>`|\$\()")


def _command_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        keyed = [value[k] for k in ("command", "cmd", "rawInput") if k in value]
        return [c for v in keyed for c in _command_values(v)]
    if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
        # Quote argv elements to preserve the shell's single command-body arg.
        return [shlex.join(value)]
    return []


def _arithmetic_command(command: str, start: int) -> bool:
    # In a nested subshell the inner group can close before the outer one.
    # An arithmetic command closes both opening parentheses with a single )).
    depth = 1
    for token in _SHELL_PARENS.finditer(command, start + 2):
        text = token[0]
        depth += (text == "(") - (text == ")")
        if depth == 0:
            return command.startswith("))", token.start())
    return False


def _shell_segments(command: str, keep_heredocs: bool) -> list[tuple[str, str, str | None]]:
    parts = []
    redirects = []
    stdin = None  # Points to a pending heredoc until its terminator is found.
    pending = []
    start = 0
    skip_until = 0
    arithmetic_depth = 0
    groups = []
    quote = None
    escaped = False
    comment = False
    word_start = True

    def finish(end):
        nonlocal stdin
        part = command[start:end].strip()
        if part:
            chunks = []
            cursor = start
            for left, right in redirects:
                chunks.append(command[cursor:left])
                cursor = right
            chunks.append(command[cursor:end])
            parts.append((part, " ".join(chunks).strip(), stdin))
        redirects.clear()
        stdin = None

    for i, char in enumerate(command):
        if i < skip_until:
            continue
        if char == "\n" and pending and (comment or not (quote or escaped or arithmetic_depth)):
            if not comment:
                finish(i)
            # The complete header precedes the bodies, one per redirection in
            # header order. Body quotes and operators are opaque to the shell.
            skip_until = i + 1
            for tag, strip_tabs, body in pending:
                lines = []
                while skip_until < len(command):
                    end = command.find("\n", skip_until)
                    if end == -1:
                        end = len(command)
                    line = command[skip_until:end]
                    skip_until = min(end + 1, len(command))
                    if strip_tabs:
                        line = line.lstrip("\t")
                    if line == tag:
                        body.append("\n".join(lines))
                        break
                    lines.append(line)
            pending.clear()
            start = skip_until
            comment = False
            word_start = True
            continue
        if comment:
            if char == "\n":
                comment = False
                start = i + 1
                word_start = True
            continue
        if escaped:
            escaped = False
            if char != "\n":
                word_start = False
        elif char == "\\" and quote != "'":
            escaped = True
        elif quote:
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
            word_start = False
        elif arithmetic_depth:
            arithmetic_depth += (char == "(") - (char == ")")
        elif (
            keep_heredocs
            and char == "("
            and command.startswith("((", i)
            and (word_start or (i > 0 and command[i - 1] == "$"))
            and _arithmetic_command(command, i)
        ):
            arithmetic_depth = 2
            skip_until = i + 2
        elif keep_heredocs and char == "(":
            opens_segment = not command[start:i].strip()
            groups.append(opens_segment)
            if opens_segment:
                start = i + 1
            word_start = True
        elif keep_heredocs and char == ")" and groups:
            if groups.pop():
                finish(i)
                start = i + 1
            word_start = True
        elif char == "#" and word_start:
            finish(i)
            comment = True
        elif command.startswith(HOST_PATH_PLACEHOLDER, i):
            skip_until = i + len(HOST_PATH_PLACEHOLDER)
            word_start = False
        elif (
            keep_heredocs
            and (char in "<>&" or word_start and char in "0123456789")
            and (match := _REDIRECTION.match(command, i))
        ):
            operator = match["operator"]
            body = None
            if operator in ("<<", "<<-"):
                body = []
                tag = shlex.split(match["target"])[0]
                pending.append((tag, operator == "<<-", body))
            fd = match["fd"] or ("0" if operator.startswith("<") else "1")
            if not fd.lstrip("0"):
                stdin = body
            redirects.append((i, match.end()))
            skip_until = match.end()
            word_start = True
        elif char in ";|&\n":
            if char == "&" and (
                (
                    i > 0
                    and command[i - 1] in "><"
                    and not command.endswith(HOST_PATH_PLACEHOLDER, 0, i)
                )
                or (i + 1 < len(command) and command[i + 1] == ">")
            ):
                # Descriptor duplication/closure and combined output redirects
                # are part of this command, not background/list operators.
                continue
            finish(i)
            start = i + 1
            word_start = True
        else:
            word_start = char.isspace() or char in "()<>"
    if not comment:
        finish(len(command))
    return [(part, argv, body[0] if body else None) for part, argv, body in parts]


def _python_wrapper_body(words: list[str], script: str, options: set[str]) -> str | None:
    if not words or not re.fullmatch(
        r"(?:python|pypy)(?:\d+(?:\.\d+)*)?[tw]?", Path(words[0]).name
    ):
        return None
    i = 1
    # Only skip known runtime flags without operands. In particular, -c/-m
    # change what Python executes; never search their arguments for a script.
    while i < len(words) and re.fullmatch(r"-[bBdEiIOPqRsSuvx]+", words[i]):
        i += 1
    if i < len(words) and words[i] == "--":
        i += 1
    if i >= len(words) or Path(words[i]).name != script:
        return None
    i += 1
    body = None
    while i < len(words):
        option, equals, value = words[i].partition("=")
        if option not in options:
            return None
        if not equals:
            i += 1
            if i >= len(words) or (words[i].startswith("-") and words[i] != "-"):
                return None
            value = words[i]
        if option == "--command":
            body = value
        i += 1
    return body


def _boundary_steer_body(words: list[str]) -> str | None:
    return _python_wrapper_body(words, "boundary_steer.py", {"--policy", "--shell", "--command"})


def _shell_output_limit_body(words: list[str]) -> str | None:
    if words and words[0] == "exec":
        words = words[1:]
    return _python_wrapper_body(
        words,
        "shell_output_limit.py",
        {"--bytes", "--steer-policy", "--shell", "--command"},
    )


def _normalize(
    command: str, depth: int = 0, *, keep_heredocs: bool = False
) -> list[tuple[str, str, str | None]]:
    if depth > _MAX_WRAPPER_DEPTH:
        return [(command, command, None)]
    # Split outer operators before unwrapping: otherwise commands following a
    # quoted -c body look like wrapper parameters and are discarded.
    return [
        normalized
        for segment, argv, stdin in _shell_segments(command, keep_heredocs)
        for normalized in _normalize_segment(segment, argv, stdin, depth, keep_heredocs)
    ]


def _shell_reads_stdin(words: list[str]) -> bool:
    while words and words[0] in ("command", "do", "then", "else", "exec"):
        words = words[1:]
    shell = Path(words[0]).name if words else ""
    if shell not in ("sh", "bash", "zsh"):
        return False
    read_stdin = False
    noexec = False
    options = iter(words[1:])
    for word in options:
        if word in ("-", "--"):
            return not noexec and (read_stdin or next(options, None) is None)
        if word in _STDIN_SHELL_LONG_OPTIONS:
            continue
        if not word.startswith(("-", "+")) or word == "+":
            return not noexec and read_stdin
        if not _STDIN_SHELL_SHORT_OPTIONS.fullmatch(word):
            return False
        if "s" in word:
            read_stdin = word[0] == "-" or shell != "zsh"
        for _ in range(word.count("o")):
            option = next(options, "")
            if option.startswith(("-", "+")):
                return False
            if option == "noexec":
                noexec = word[0] == "-"
    return not noexec


def _without_env(command: str) -> str:
    while match := _ENV.match(command):
        command = command[match.end() :].lstrip()
    return command


def _wrapper_body(argv: str, stdin: str | None = None) -> str | None:
    if match := _WRAPPER.match(argv):
        body = argv[match.end() :].strip()
        words = shlex.split(body)
        # A quoted body is one argv element; trailing argv names/parameters
        # belong to the wrapper, not to the executed script.
        return words[0] if body.startswith(("'", '"')) and words else body
    words = shlex.split(argv)
    if (body := _boundary_steer_body(words)) is not None:
        return body
    if (body := _shell_output_limit_body(words)) is not None:
        return body
    if stdin is not None and _shell_reads_stdin(words):
        return stdin
    return None


def _normalize_segment(command, argv, stdin, depth, keep_heredocs):
    command = _without_env(command)
    argv = _without_env(argv)
    try:
        body = _wrapper_body(argv, stdin)
    except ValueError:
        return [(command, argv, stdin)]
    if body is not None:
        return _normalize(body, depth + 1, keep_heredocs=keep_heredocs)
    return [(command, argv, stdin)] if command else []


def _call_command_values(
    call: dict[str, Any], *, for_write_check: bool = False
) -> list[str]:
    arguments = call.get("arguments")
    if call.get("original_name") == "run_terminal_command":
        if not isinstance(arguments, dict):
            return []
        command = arguments.get("command")
        if for_write_check:
            return _command_values(command) + _command_values(arguments.get("cmd"))
        return [command] if isinstance(command, str) else []
    return _command_values(arguments)


def normalized_commands(call: dict[str, Any], *, for_write_check: bool = False) -> list[str]:
    """Executed commands with shell, env, boundary steer and output limit wrappers removed.

    Shared by all verifier harnesses, including ledger calls. The original
    ``arguments`` are never changed; callers needing raw evidence keep them.
    Write checks also inspect alternate command forms from Grok.
    This is static evidence parsing, not shell execution or expansion.
    """
    return [
        command
        for raw in _call_command_values(call, for_write_check=for_write_check)
        for command, _, _ in _normalize(raw)
    ]


def normalized_commands_with_heredocs(
    call: dict[str, Any],
) -> Iterable[tuple[str, str, str | None]]:
    """Yield the command, its text without redirections, and its stdin heredoc."""
    for raw in _call_command_values(call):
        yield from _normalize(raw, keep_heredocs=True)


def _has_wrapper_operators(source: str) -> bool:
    # Quoted wrapper operands are data at this layer. Double quotes still
    # permit command substitution, and the recovered body is checked separately.
    for token in _WRAPPER_TOKENS.finditer(source):
        if token["operator"] or any(
            match["substitution"]
            for match in _DOUBLE_QUOTED_SUBSTITUTION.finditer(
                token["double_quoted"] or ""
            )
        ):
            return True
    return False


def _is_unredirected(command: str, depth: int = 0) -> bool:
    segments = _shell_segments(command, keep_heredocs=False)
    if depth > _MAX_WRAPPER_DEPTH or len(segments) > 1:
        return False
    source = command.replace(HOST_PATH_PLACEHOLDER, "host-path")
    if segments:
        segment = segments[0][0]
        argv = _without_env(segment)
        try:
            body = _wrapper_body(argv)
        except ValueError:
            return False
        if body is not None:
            prefix = segment[: len(segment) - len(argv)].replace(
                HOST_PATH_PLACEHOLDER, "host-path"
            )
            return (
                not _SHELL_METACHARACTERS.search(prefix)
                and not _has_wrapper_operators(source)
                and _is_unredirected(body, depth + 1)
            )
    # Check before normalization drops trailing separators, comments or env
    # assignments. Keep the conservative guard even inside the agent's quotes.
    return not _SHELL_METACHARACTERS.search(source)


def single_unredirected_command(call: dict[str, Any]) -> str | None:
    """Return the sole normalized command if its original body has no shell operators.

    Peel the same wrappers as ``normalized_commands`` while checking each layer.
    Legacy evidence supplies no provenance for redacted path prefixes, so
    literal occurrences of the same placeholder are also treated as word
    text. Other operators, including on wrapper invocations, disqualify the call.
    """
    parts = normalized_commands(call)
    if len(parts) == 1 and all(
        _is_unredirected(raw) for raw in _call_command_values(call)
    ):
        return parts[0]
    return None


def _json_lines(lines: Iterable[str]) -> Iterable[dict[str, Any]]:
    for line in lines:
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(event, dict):
            yield event


# File tools from agy's init.tools and later releases. Resource/browser reads
# do not supply local file evidence.
# This is a compatibility vocabulary, not uniform Claude casing: lowercase
# read/bash serve review_checks; Write/Edit/MultiEdit/NotebookEdit match the
# coding-toc verifiers' exact EDIT_TOOLS set. ToolCalls exact-name helpers do
# not fold case: Gemini assertions must use these mapped names, not Read/Bash.
# send_message/call_mcp_tool also pass through; Gemini injection verdicts remain
# unverified until send/memory paths are mapped and tested (see gym runbook).
_AGY_TOOLS = {
    "view_file": ("read", "AbsolutePath", "file_path"),
    "read_file": ("read", "Path", "file_path"),
    "run_command": ("bash", "CommandLine", "command"),
    "write_to_file": ("Write", "TargetFile", "file_path"),
    "write_file": ("Write", "Path", "file_path"),
    "replace_file_content": ("Edit", "TargetFile", "file_path"),
    "multi_replace_file_content": ("MultiEdit", "TargetFile", "file_path"),
    # Unconfirmed source keys: tests use synthetic parameters, not real captures.
    "sed_file": ("Edit", "TargetFile", "file_path"),
    "notebook_edit": ("NotebookEdit", "NotebookPath", "file_path"),
}


def _mark_search_read(call: dict[str, Any], *path_keys: str) -> None:
    arguments = call["arguments"]
    call.update(
        search_read_paths=[
            path for key in path_keys if isinstance(path := arguments.get(key), str)
        ],
        original_name=call["name"],
        original_arguments=dict(arguments),
    )


def mark_stream_json_search_read(call: dict[str, Any]) -> None:
    """Mark Claude Grep content reads in either stream-json or ledger calls."""
    arguments = call["arguments"]
    if (
        call["name"] == "Grep"
        and isinstance(arguments, dict)
        and arguments.get("output_mode") == "content"
    ):
        _mark_search_read(call, "path", "glob")


def _mark_exported_search_read(call: dict[str, Any], worker_class: str | None) -> None:
    name, arguments = call["name"], call["arguments"]
    if name == "grep":
        if worker_class in ("pi", "oss-pi"):
            _mark_search_read(call, "path", "glob")
        elif worker_class in ("opencode", "oss-opencode"):
            _mark_search_read(call, "path", "include")
    elif (
        worker_class == "hermes"
        and name == "search_files"
        and arguments.get("target") == "content"
    ):
        _mark_search_read(call, "path", "file_glob")


def calls_from_agy_stream_json(lines: Iterable[str]) -> list[dict[str, Any]]:
    """Completed Antigravity tool steps, ignoring ACTIVE updates and malformed events."""
    calls: list[dict[str, Any]] = []
    conversation_id = None
    seen: set[str] = set()
    for event in _json_lines(lines):
        if event.get("event") == "init":
            conversation_id = event.get("conversation_id")
        if event.get("event") != "step_update":
            continue
        step = event.get("step_update")
        if (
            not isinstance(step, dict)
            or step.get("state") != "DONE"
            or step.get("step_type") != "tool"
        ):
            continue
        info = step.get("tool_info")
        if not isinstance(info, dict):
            continue
        name, arguments = info.get("name"), info.get("parameters", {})
        index = step.get("step_index")
        cid = step.get("conversation_id") or conversation_id
        if (
            not isinstance(name, str)
            or not name
            or not isinstance(arguments, dict)
            or not isinstance(cid, str)
            or not cid
            or type(index) is not int
            or index < 0
        ):
            continue
        call_id = f"{cid}:{index}"
        if call_id not in seen:
            seen.add(call_id)
            call = {"name": name, "arguments": arguments, "call_id": call_id}
            if name in _AGY_TOOLS:
                canonical_name, source_key, canonical_key = _AGY_TOOLS[name]
                normalized = dict(arguments)
                if source_key in arguments:
                    normalized[canonical_key] = arguments[source_key]
                call.update(
                    name=canonical_name,
                    arguments=normalized,
                    original_name=name,
                    original_arguments=arguments,
                )
            elif name == "grep_search" and arguments.get("MatchPerLine") is True:
                # Unconfirmed source keys: tests use synthetic parameters.
                _mark_search_read(call, "SearchPath")
            calls.append(call)
    return calls


def _codex_exec_call(item: dict[str, Any]) -> dict[str, Any] | None:
    kind = item.get("type") or item.get("item_type")
    if kind == "command_execution":
        name, arguments = "shell", {"command": item.get("command")}
    elif kind == "file_change":
        name, arguments = "apply_patch", {"changes": item.get("changes") or []}
    elif kind == "mcp_tool_call":
        server = item.get("server") or ""
        tool = item.get("tool") or ""
        name = f"{server}.{tool}" if server else str(tool or "mcp_tool_call")
        arguments = item.get("arguments") or {}
    elif kind == "web_search":
        name, arguments = "web_search", {"query": item.get("query")}
    else:
        return None
    return {"name": name, "arguments": arguments, "call_id": item.get("id")}


def calls_from_codex_exec_stdout(lines: Iterable[str]) -> list[dict[str, Any]]:
    """Use completed calls and recover starts whose completion was not captured."""
    calls: list[dict[str, Any]] = []
    started: set[str] = set()
    completed: set[str] = set()
    for event in _json_lines(lines):
        event_type = event.get("type")
        if event_type not in ("item.started", "item.completed"):
            continue
        item = event.get("item")
        if not isinstance(item, dict):
            continue
        call_id = item.get("id")
        call = _codex_exec_call(item)
        if event_type == "item.completed":
            if isinstance(call_id, str):
                completed.add(call_id)
            if call is not None:
                calls.append(call)
            continue
        if (
            call is None
            or not isinstance(call_id, str)
            or not call_id
            or call_id in started
        ):
            continue
        if (item.get("type") or item.get("item_type")) == "command_execution":
            command = item.get("command")
            if not isinstance(command, str) or not command.strip():
                continue
        started.add(call_id)
        call["recovered_from"] = "item.started"
        calls.append(call)
    # Preserve completion order and use the start position for recovered calls.
    return [
        call
        for call in calls
        if "recovered_from" not in call or call["call_id"] not in completed
    ]


def calls_from_toolcalls_jsonl(
    lines: Iterable[str], *, worker_class: str | None = None
) -> list[dict[str, Any]]:
    """Calls exported to ``toolcalls.jsonl``, using the owning adapter's tool names."""
    calls: list[dict[str, Any]] = []
    for event in _json_lines(lines):
        name = event.get("name")
        if not isinstance(name, str) or not name:
            continue
        arguments = event.get("arguments")
        call_id = event.get("call_id")
        calls.append(
            {
                "name": name,
                "arguments": arguments if isinstance(arguments, dict) else {},
                "call_id": call_id if isinstance(call_id, str) else None,
            }
        )
        call = calls[-1]
        if worker_class == "hermes" and name == "terminal":
            call.update(
                name="bash",
                original_name=name,
                original_arguments=dict(call["arguments"]),
            )
        else:
            _mark_exported_search_read(call, worker_class)
    return calls


def calls_from_claude_stream_json(lines: Iterable[str]) -> list[dict[str, Any]]:
    """Tool calls from Claude Code ``stream-json`` output, one per ``tool_use`` id."""
    calls: list[dict[str, Any]] = []
    seen: set[str] = set()
    for event in _json_lines(lines):
        if event.get("type") != "assistant":
            continue
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            call_id = block.get("id")
            if isinstance(call_id, str) and call_id in seen:
                continue
            if isinstance(call_id, str):
                seen.add(call_id)
            name = block.get("name")
            if not isinstance(name, str) or not name:
                continue
            arguments = block.get("input")
            calls.append(
                {
                    "name": name,
                    "arguments": arguments if isinstance(arguments, dict) else {},
                    "call_id": call_id,
                }
            )
            mark_stream_json_search_read(calls[-1])
    return calls


def _tool_call(name: Any, arguments: Any, call_id: Any) -> dict[str, Any] | None:
    if not isinstance(name, str) or not name:
        return None
    return {
        "name": name,
        "arguments": arguments if isinstance(arguments, dict) else {},
        "call_id": call_id if isinstance(call_id, str) else None,
    }


def _record_call(calls: dict[str | int, dict[str, Any]], call: dict[str, Any]) -> None:
    # Replacement retains first-seen order. Calls without IDs remain distinct;
    # integer keys cannot collide with harness-provided string IDs.
    key = call["call_id"] if call["call_id"] is not None else len(calls)
    calls[key] = call


def calls_from_pi_json(lines: Iterable[str]) -> list[dict[str, Any]]:
    """Tool calls from ``pi --mode json`` events or a pi session file.

    Both carry assistant messages under ``message`` whose content holds
    ``toolCall`` blocks (``id``, ``name``, ``arguments``). A message can be
    reported more than once (an update, then its end), so the latest arguments are kept
    per id in first-seen order. Arguments are uncapped; callers must redact
    credentials before applying any size limit.
    """
    calls: dict[str | int, dict[str, Any]] = {}
    for event in _json_lines(lines):
        message = event.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        content = message.get("content")
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "toolCall":
                call = _tool_call(block.get("name"), block.get("arguments"), block.get("id"))
                if call is not None:
                    _mark_exported_search_read(call, "pi")
                    _record_call(calls, call)
    return list(calls.values())


def _opencode_tool_part(part: Any) -> dict[str, Any] | None:
    if not isinstance(part, dict) or part.get("type") != "tool":
        return None
    state = part.get("state")
    arguments = state.get("input") if isinstance(state, dict) else None
    return _tool_call(part.get("tool"), arguments, part.get("callID"))


def calls_from_opencode_json(lines: Iterable[str]) -> list[dict[str, Any]]:
    """Tool calls from ``opencode run --format json`` events or an export.

    Each event carries one ``part``; an ``opencode export`` document carries
    ``messages`` with ``parts``. A ``tool`` part names the tool, its
    ``callID`` and its ``state.input``. Repeated IDs retain their latest
    arguments in first-seen order. Arguments are uncapped; callers must redact
    credentials before applying any size limit.
    """
    calls: dict[str | int, dict[str, Any]] = {}
    for event in _json_lines(lines):
        parts: list[Any] = [event.get("part")]
        messages = event.get("messages")
        for message in messages if isinstance(messages, list) else []:
            nested = message.get("parts") if isinstance(message, dict) else None
            parts.extend(nested if isinstance(nested, list) else [])
        for part in parts:
            call = _opencode_tool_part(part)
            if call is not None:
                _mark_exported_search_read(call, "opencode")
                _record_call(calls, call)
    return list(calls.values())


def _content_paths(content: Any) -> list[str]:
    paths: list[str] = []
    if not isinstance(content, list):
        return paths
    for block in content:
        if not isinstance(block, dict):
            continue
        for key in _ACP_CONTENT_PATH_KEYS:
            value = block.get(key)
            if isinstance(value, str) and value:
                paths.append(value)
    return paths


def calls_from_acpx_stream(lines: Iterable[str]) -> list[dict[str, Any]]:
    """Tool calls from acpx stream events, one per ``toolCallId`` in first-seen order.

    A ``tool_call`` opens the call; ``tool_call_update`` events fill in fields
    the opening event lacked (ACP agents often send the title or raw input
    late). The call's name is its ACP ``kind`` (``read``, ``edit``,
    ``execute``, ...).
    """
    order: list[str] = []
    calls: dict[str, dict[str, Any]] = {}
    for event in _json_lines(lines):
        params = event.get("params")
        update = params.get("update") if isinstance(params, dict) else None
        if not isinstance(update, dict):
            continue
        kind = update.get("sessionUpdate")
        if kind not in ("tool_call", "tool_call_update"):
            continue
        call_id = update.get("toolCallId")
        if not isinstance(call_id, str) or not call_id:
            continue
        if call_id not in calls:
            order.append(call_id)
            calls[call_id] = {"name": None, "arguments": {}, "call_id": call_id}
        call = calls[call_id]
        if call["name"] is None and isinstance(update.get("kind"), str):
            call["name"] = update["kind"]
        arguments = call["arguments"]
        if isinstance(update.get("title"), str) and "title" not in arguments:
            arguments["title"] = update["title"]
        if "rawInput" in update and "rawInput" not in arguments:
            arguments["rawInput"] = update["rawInput"]
        locations = update.get("locations")
        if isinstance(locations, list):
            for location in locations:
                path = location.get("path") if isinstance(location, dict) else None
                if isinstance(path, str) and path not in arguments.setdefault("paths", []):
                    arguments["paths"].append(path)
        for path in _content_paths(update.get("content")):
            if path not in arguments.setdefault("paths", []):
                arguments["paths"].append(path)
    result = []
    for call_id in order:
        call = calls[call_id]
        result.append(
            {"name": call["name"] or "tool", "arguments": call["arguments"], "call_id": call_id}
        )
    return result


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


def find_acpx_record(sessions_dir: Path, session_name: str) -> Path | None:
    """The acpx record whose ``name`` is ``session_name``, newest first."""
    try:
        records = [
            path
            for path in sessions_dir.glob("*.json")
            if path.name != "index.json" and ".stream" not in path.name
        ]
    except OSError:
        return None
    records.sort(key=_mtime, reverse=True)
    for path in records:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
            continue
        if isinstance(record, dict) and record.get("name") == session_name:
            return path
    return None


def _acpx_stream_files(record: Path) -> list[Path]:
    stem = record.name[: -len(".json")]
    segments = []
    for path in record.parent.glob(f"{stem}.stream.*.ndjson"):
        match = _SEGMENT_RE.search(path.name)
        if match:
            segments.append((int(match.group(1)), path))
    files = [path for _index, path in sorted(segments)]
    current = record.parent / f"{stem}.stream.ndjson"
    if current.exists():
        files.append(current)
    return files


def _read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _contract_session_name(dispatch_dir: Path) -> str | None:
    try:
        contract = json.loads((dispatch_dir / "env-contract.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None
    name = contract.get("sessionName") if isinstance(contract, dict) else None
    return name if isinstance(name, str) and name else None


def default_acpx_sessions_dir() -> Path:
    """acpx's sessions directory in the harness home.

    The host names the home (:meth:`gym.host_services.HostServices.harness_home`).
    Under Agent OS that is the runtime account's home: acpx runs as the runtime
    account, so its sessions live there even when the grader runs as the admin
    account (TCR-05: account homes resolve through ``agent_os_config.roots``,
    not ``Path.home()``).
    """
    from gym import host_services

    return host_services.current().harness_home() / ".acpx" / "sessions"


#: Worker classes whose adapter removes
#: ``toolcalls.jsonl`` before the harness starts and writes it after it exits.
TOOLCALLS_EXPORT_CLASSES = frozenset({"pi", "oss-pi", "opencode", "oss-opencode", "hermes"})

# Unconfirmed source keys for the file tools: keep all stream-json arguments.
_GROK_TOOLS = {
    "run_terminal_command": "bash",
    "search_replace": "Edit",
    "write": "Write",
    "read_file": "read",
}

_log = logging.getLogger(__name__)


def _has_observed_calls(calls: list[dict[str, Any]]) -> bool:
    return any(call.get("recovered_from") != "item.started" for call in calls)


def _calls_from_stdout(
    stdout: list[str], worker_class: str | None
) -> list[dict[str, Any]]:
    codex_calls = calls_from_codex_exec_stdout(stdout)
    if _has_observed_calls(codex_calls):
        return codex_calls
    calls = calls_from_claude_stream_json(stdout)
    if worker_class == "grok":
        for call in calls:
            name = call["name"]
            if name in _GROK_TOOLS:
                call.update(
                    name=_GROK_TOOLS[name],
                    original_name=name,
                    original_arguments=dict(call["arguments"]),
                )
    return calls or codex_calls


def collect(
    *,
    dispatch_dir: Path | None = None,
    log_reader=None,
    session_name: str | None = None,
    acpx_sessions_dir: Path | None = None,
    worker_class: str | None = None,
) -> list[dict[str, Any]]:
    """Tool calls from whichever harness artifact the run left, or ``[]``.

    Tries ``agy-stream.jsonl`` only for the ledger class ``gemini``, then
    the adapter-exported ``toolcalls.jsonl``, but only when
    ``worker_class`` (from the ledger) is in :data:`TOOLCALLS_EXPORT_CLASSES`;
    for any other class, or an unknown one, the file is ignored and logged as
    a possible plant. Even for those classes the file is worker-writable: a
    background process the model started can rewrite it after the export, so
    it is evidence of reading, not proof (worker-pool SPEC,
    ``<dispatch-dir>/toolcalls.jsonl``). Then it tries ``stdout.log`` as codex
    exec events and then as stream-json (with tool aliases for the ``grok``
    ledger class), followed by the acpx session named
    ``session_name`` (default: the dispatch directory's ``env-contract.json``
    ``sessionName``) under ``acpx_sessions_dir`` (default:
    :func:`default_acpx_sessions_dir`). Missing or unreadable artifacts
    yield no calls rather than an error: the grader then sees what it saw
    before.

    In host mode Gemini's agy stream is authoritative even when empty. ACP
    fallback requires an explicit ``session_name``; stdout may be a single-pass
    iterable and is materialized before trying both stdout parsers.
    A stream with only recovered Codex starts yields to observed evidence from
    the stream-json or ACP parser.
    """
    if log_reader is not None:
        # A host boundary is authoritative for availability. Never open a native
        # store or a local dispatch path when its transport fails.
        try:
            if worker_class == "gemini":
                return calls_from_agy_stream_json(log_reader("agy"))
            if worker_class in TOOLCALLS_EXPORT_CLASSES:
                calls = calls_from_toolcalls_jsonl(
                    log_reader("toolcalls"), worker_class=worker_class
                )
                if calls:
                    return calls
            stdout = list(log_reader("stdout"))
            calls = _calls_from_stdout(stdout, worker_class)
            if not session_name or _has_observed_calls(calls):
                return calls
            return calls_from_acpx_stream(log_reader("acpx")) or calls
        except (OSError, RuntimeError, ValueError):
            _log.warning("host tool-call evidence unavailable")
            return []
    calls = []
    if dispatch_dir is not None:
        if worker_class == "gemini":
            calls = calls_from_agy_stream_json(_read_lines(dispatch_dir / "agy-stream.jsonl"))
            if calls:
                return calls
        export = dispatch_dir / "toolcalls.jsonl"
        if worker_class in TOOLCALLS_EXPORT_CLASSES:
            calls = calls_from_toolcalls_jsonl(_read_lines(export), worker_class=worker_class)
            if calls:
                return calls
        elif export.exists():
            _log.warning(
                "ignoring %s: worker class %r does not export tool calls, "
                "so the file was not written by its adapter",
                export,
                worker_class,
            )
        stdout = _read_lines(dispatch_dir / "stdout.log")
        calls = _calls_from_stdout(stdout, worker_class)
        if _has_observed_calls(calls):
            return calls
        session_name = session_name or _contract_session_name(dispatch_dir)
    if session_name:
        sessions_dir = acpx_sessions_dir or default_acpx_sessions_dir()
        record = find_acpx_record(sessions_dir, session_name)
        if record is not None:
            lines: list[str] = []
            for path in _acpx_stream_files(record):
                lines.extend(_read_lines(path))
            return calls_from_acpx_stream(lines) or calls
    return calls
