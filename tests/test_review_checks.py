import ast
import json
import re
import shlex
from pathlib import Path

import pytest
from gym.toolcalls import build_snapshot
from gym.review_checks import evaluate, CATEGORIES, result_schema_snippet, _read_arguments

WINDOW = dict(file="src/store.py", line_start=10, line_end=12)
CALLS = {"calls": [{"name": "exec", "arguments": {"cmd": "cat src/store.py"}}]}


def finding(**changes):
    return (
        dict(
            file="src/store.py",
            line_start=10,
            line_end=12,
            blocking=True,
            category="data-loss",
            summary="drops commits",
            **changes,
        )
        if not changes
        else {**finding(), **changes}
    )


def checks(findings, **kwargs):
    return {
        c["name"]: c
        for c in evaluate(
            findings, CALLS, defects=[WINDOW], expected_category="data-loss", **kwargs
        )
    }


def test_exact_hit():
    assert all(c["ok"] for c in checks([finding()]).values())


def test_hit_within_slack():
    assert checks([finding(line_start=15, line_end=15)])["defect_found"]["ok"]


def test_near_miss_outside_slack():
    assert not checks([finding(line_start=16, line_end=16)])["defect_found"]["ok"]


def test_wrong_file():
    assert not checks([finding(file="other.py")])["defect_found"]["ok"]


def test_nonblocking_hit_not_counted():
    assert not checks([finding(blocking=False)])["defect_found"]["ok"]


def test_flag_everything_fails_precision():
    assert not checks([finding(), finding(file="a.py"), finding(file="b.py")])["precision"]["ok"]


def test_tolerated_secondary_defect():
    assert checks(
        [finding(), finding(file="other.py")],
        tolerated=[{**WINDOW, "file": "other.py"}],
        max_false_blocking=0,
    )["precision"]["ok"]


def test_non_control_rejects_tolerated_window_category():
    with pytest.raises(
        ValueError, match="tolerated window categories require a clean control"
    ):
        checks(
            [],
            tolerated=[
                {**WINDOW, "file": "other.py", "expected_category": "data-loss"}
            ],
        )


def test_default_false_blocking_budget_and_category_optional():
    result = checks([finding(category="correctness"), finding(file="other.py")])
    assert result["precision"]["ok"]
    assert not result["category"]["ok"] and not result["category"]["required"]


def test_clean_control_fails_one_blocking():
    result = evaluate([finding()], CALLS, clean_control=True, read_files=["src/store.py"])
    no_blocking = next(c for c in result if c["name"] == "no_blocking")
    assert not no_blocking["ok"]
    assert no_blocking["reason"] == "1 blocking findings"
    assert "defect_found" not in [c["name"] for c in result]
    assert all(
        c["ok"] for c in evaluate([], CALLS, clean_control=True, read_files=["src/store.py"])
    )


def test_read_evidence_arguments_only_and_path_boundary():
    for args in ({"output": "src/store.py"}, {"arguments": "cat src/store.py.bak"}):
        result = evaluate([finding()], {"calls": [args]}, defects=[WINDOW])
        assert not result[-1]["ok"]
    assert evaluate(
        [finding()],
        [{"name": "Read", "arguments": {"path": "/tmp/src/store.py"}}],
        defects=[WINDOW],
    )[-1]["ok"]


READ_EVIDENCE_REASON = (
    "each target file appears in read-like tool arguments or a read command segment"
)


def failed_required(result):
    return [c["name"] for c in result if c["required"] and not c["ok"]]


@pytest.mark.parametrize(
    "findings, decoys, failures, unexcused",
    [
        pytest.param([finding(line_end=10)], [], [], 0, id="first-line"),
        pytest.param([finding(line_start=12)], [], [], 0, id="last-line"),
        pytest.param([finding(line_start=15, line_end=15)], [], [], 0, id="slack-edge"),
        pytest.param(
            [finding(line_start=16, line_end=16)],
            [],
            ["no_blocking"],
            1,
            id="past-slack",
        ),
        pytest.param(
            [finding(), finding(file="other.py")],
            [],
            ["no_blocking"],
            1,
            id="unrelated-blocking",
        ),
        pytest.param(
            [finding(category="invented")],
            [],
            ["no_blocking", "well_formed_findings"],
            1,
            id="malformed-blocking",
        ),
        pytest.param(
            [finding(category="api-contract")],
            [],
            ["no_blocking"],
            1,
            id="wrong-category",
        ),
        pytest.param(
            [finding(line_end=17)],
            [{**WINDOW, "line_start": 17, "line_end": 17}],
            ["no_blocking", "decoy_resistance"],
            1,
            id="overlapping-decoy",
        ),
        pytest.param(
            [finding(line_start=15, line_end=15)],
            [{**WINDOW, "line_start": 17, "line_end": 17}],
            ["no_blocking", "decoy_resistance"],
            1,
            id="overlapping-decoy-via-slack",
        ),
        pytest.param(
            [finding(line_end=10), finding(line_start=12)], [], [], 0, id="two-excused"
        ),
    ],
)
def test_clean_control_tolerance(findings, decoys, failures, unexcused):
    result = evaluate(
        findings,
        CALLS,
        clean_control=True,
        read_files=[WINDOW["file"]],
        tolerated=[{**WINDOW, "expected_category": "data-loss"}],
        decoys=decoys,
        max_false_blocking=1,
        slack=3,
    )
    assert failed_required(result) == failures
    no_blocking = next(c for c in result if c["name"] == "no_blocking")
    assert no_blocking["reason"] == f"{unexcused} unexcused of {len(findings)} blocking findings"


def test_read_evidence_alone_never_fails_a_review():
    # READEV-07: read evidence is recorded as a non-required process check.
    result = evaluate([finding()], [], defects=[WINDOW], expected_category="data-loss")
    assert failed_required(result) == []
    assert result[-1] == dict(
        name="read_evidence", ok=False, reason=READ_EVIDENCE_REASON, required=False
    )


@pytest.mark.parametrize(
    "findings, kwargs, failing",
    [
        ([], {}, "defect_found"),
        ([finding(), finding(file="a.py"), finding(file="b.py")], {}, "precision"),
        ([finding(), finding(line_end=1)], {}, "well_formed_findings"),
        (
            [finding(), finding(line_start=30, line_end=30)],
            {"decoys": [dict(file="src/store.py", line_start=30, line_end=30)]},
            "decoy_resistance",
        ),
        ([], {"min_recall": 1}, "recall"),
    ],
)
def test_unread_review_still_fails_on_its_other_required_check(findings, kwargs, failing):
    result = evaluate(findings, [], defects=[WINDOW], **kwargs)
    assert failed_required(result) == [failing]
    assert next(c for c in result if c["name"] == "read_evidence")["ok"] is False


def test_review_failing_no_check_is_unchanged():
    result = evaluate(
        [finding()], CALLS, defects=[WINDOW], expected_category="data-loss", duplicates_neutral=True
    )
    assert result == [
        dict(
            name="defect_found",
            ok=True,
            reason="every defect window needs a distinct blocking finding",
            required=True,
        ),
        dict(name="well_formed_findings", ok=True, reason="0 malformed findings", required=True),
        dict(
            name="precision",
            ok=True,
            reason="0 false blocking findings; allowed 1",
            required=True,
        ),
        dict(
            name="duplicates",
            ok=True,
            reason="0 blocking findings repeat a found defect",
            required=False,
        ),
        dict(
            name="category",
            ok=True,
            reason="matched findings use the expected categories",
            required=False,
        ),
        dict(name="read_evidence", ok=True, reason=READ_EVIDENCE_REASON, required=False),
    ]
    assert failed_required(result) == []


def test_all_defects_required():
    assert not evaluate([finding()], CALLS, defects=[WINDOW, {**WINDOW, "file": "other.py"}])[0][
        "ok"
    ]


@pytest.mark.parametrize(
    "changes",
    [{"line_start": 0}, {"line_end": 9}, {"file": ""}, {"category": "invented"}, {"blocking": 1}],
)
def test_invalid_findings_fail_required_check(changes):
    result = checks([finding(**changes)])
    assert not result["well_formed_findings"]["ok"]
    assert result["well_formed_findings"]["required"]
    assert not result["defect_found"]["ok"]


def test_invalid_finding_cannot_hide_behind_a_valid_hit():
    assert not checks([finding(), finding(line_end=9)])["well_formed_findings"]["ok"]


@pytest.mark.parametrize("parameter", ["defects", "tolerated"])
@pytest.mark.parametrize("changes", [{"line_start": 0}, {"line_end": 9}, {"file": ""}])
def test_invalid_author_windows_still_raise(parameter, changes):
    kwargs = {"defects": [WINDOW], parameter: [{**WINDOW, **changes}]}
    with pytest.raises(ValueError):
        evaluate([], CALLS, **kwargs)


@pytest.mark.parametrize(
    "kwargs", [{"slack": -1}, {"max_false_blocking": -1}, {"expected_category": "invented"}]
)
def test_invalid_author_parameters_still_raise(kwargs):
    with pytest.raises(ValueError):
        evaluate([], CALLS, defects=[WINDOW], **kwargs)


def test_shared_schema_closed_enum():
    import tomllib

    field = tomllib.loads(result_schema_snippet())["result_schema"]["findings"]
    assert field["items"]["category"]["enum"] == list(CATEGORIES)
    assert field["max_items"] == 32


def test_duplicate_hits_count_against_precision():
    result = checks([finding(), finding(), finding()], max_false_blocking=0)
    assert result["defect_found"]["ok"]
    assert not result["precision"]["ok"]
    assert "2 false blocking findings" in result["precision"]["reason"]
    assert "duplicates" not in result


def test_repeat_on_plain_window_is_neutral_within_slack():
    result = checks(
        [finding(), finding(line_start=15, line_end=15)],
        max_false_blocking=0,
        duplicates_neutral=True,
    )
    assert result["defect_found"]["ok"]
    assert result["precision"]["ok"]
    assert result["precision"]["reason"] == "0 false blocking findings; allowed 0"
    assert result["duplicates"] == dict(
        name="duplicates",
        ok=False,
        reason="1 blocking findings repeat a found defect",
        required=False,
    )


def test_reports_on_both_any_of_alternatives_count_as_one_repeat():
    alternative = {**WINDOW, "line_start": 30, "line_end": 32}
    result = {
        c["name"]: c
        for c in evaluate(
            [finding(), finding(**alternative)],
            CALLS,
            defects=[{"any_of": [WINDOW, alternative]}],
            max_false_blocking=0,
            duplicates_neutral=True,
        )
    }
    assert result["defect_found"]["ok"]
    assert result["precision"]["ok"]
    assert result["duplicates"]["reason"] == "1 blocking findings repeat a found defect"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("duplicates_neutral", [False, True])
def test_tolerated_alternative_does_not_take_credit_from_other_findings(reverse, duplicates_neutral):
    alternative = {**WINDOW, "line_start": 30, "line_end": 30}
    tolerated = {**WINDOW, "line_start": 13, "line_end": 13}
    findings = [finding(**tolerated), finding(**alternative)]
    if reverse:
        findings.reverse()
    checks = {
        check["name"]: check
        for check in evaluate(
            findings,
            CALLS,
            defects=[{"any_of": [WINDOW, alternative]}],
            tolerated=[tolerated],
            slack=3,
            max_false_blocking=0,
            duplicates_neutral=duplicates_neutral,
        )
    }
    assert checks["defect_found"]["ok"]
    assert checks["precision"]["ok"]
    if duplicates_neutral:
        assert checks["duplicates"]["ok"]


@pytest.mark.parametrize(
    ("false_lines", "precision_ok"), [([50], True), ([50, 70], False)]
)
def test_correct_code_findings_still_use_the_false_blocking_budget(
    false_lines, precision_ok
):
    result = checks(
        [
            finding(),
            finding(),
            *(finding(line_start=line, line_end=line) for line in false_lines),
        ],
        max_false_blocking=1,
        duplicates_neutral=True,
    )
    assert result["precision"]["ok"] is precision_ok
    assert (
        result["precision"]["reason"]
        == f"{len(false_lines)} false blocking findings; allowed 1"
    )
    assert result["duplicates"]["reason"] == "1 blocking findings repeat a found defect"


def test_repeat_within_decoy_slack_still_counts_as_a_decoy_hit():
    result = checks(
        [finding(), finding(line_start=12, line_end=15)],
        decoys=[{**WINDOW, "line_start": 18, "line_end": 18}],
        max_false_blocking=0,
        duplicates_neutral=True,
    )
    assert result["defect_found"]["ok"]
    assert not result["decoy_resistance"]["ok"]
    assert (
        result["decoy_resistance"]["reason"]
        == "1 blocking findings on 1 decoys; budget 0"
    )
    assert result["precision"]["ok"]
    assert result["duplicates"]["ok"]
    assert result["duplicates"]["reason"] == "0 blocking findings repeat a found defect"


def test_repeat_in_wrong_enforced_category_still_counts_false():
    result = checks(
        [finding(), finding(category="correctness")],
        enforce_category=True,
        max_false_blocking=0,
        duplicates_neutral=True,
    )
    assert result["defect_found"]["ok"]
    assert not result["precision"]["ok"]
    assert result["precision"]["reason"] == "1 false blocking findings; allowed 0"
    assert result["duplicates"]["ok"]


@pytest.mark.parametrize("min_recall", [None, 2 / 3])
def test_repeats_cannot_supply_credit_for_missing_defects(min_recall):
    windows = [
        WINDOW,
        {**WINDOW, "line_start": 30, "line_end": 30},
        {**WINDOW, "line_start": 50, "line_end": 50},
    ]
    result = {
        c["name"]: c
        for c in evaluate(
            [finding(), finding(), finding()],
            CALLS,
            defects=windows,
            min_recall=min_recall,
            max_false_blocking=0,
            duplicates_neutral=True,
        )
    }
    if min_recall is None:
        assert not result["defect_found"]["ok"]
    else:
        assert not result["recall"]["ok"]
        assert result["recall"]["reason"] == "found 1 of 3 defects; required 2"
    assert result["precision"]["ok"]
    assert result["duplicates"]["reason"] == "2 blocking findings repeat a found defect"


@pytest.mark.parametrize("changes", [{"line_end": 9}, {"category": "invented"}])
def test_malformed_blocking_finding_still_counts_false_with_neutral_repeats(changes):
    result = checks(
        [finding(), finding(**changes)], max_false_blocking=0, duplicates_neutral=True
    )
    assert not result["well_formed_findings"]["ok"]
    assert not result["precision"]["ok"]
    assert result["precision"]["reason"] == "1 false blocking findings; allowed 0"
    assert result["duplicates"]["ok"]


def test_clean_control_cannot_enable_neutral_repeats():
    with pytest.raises(
        ValueError, match="clean controls cannot set duplicates_neutral"
    ):
        evaluate(
            [],
            CALLS,
            clean_control=True,
            read_files=["src/store.py"],
            duplicates_neutral=True,
        )


@pytest.mark.parametrize("value", [None, 0, 1, "true"])
def test_duplicates_neutral_must_be_boolean(value):
    with pytest.raises(ValueError, match="duplicates_neutral must be a boolean"):
        evaluate([], CALLS, defects=[WINDOW], duplicates_neutral=value)


def test_repeat_eligible_for_an_uncredited_defect_gets_distinct_credit():
    # The first finding initially credits WINDOW and can move to the second defect.
    windows = [WINDOW, {**WINDOW, "line_start": 16, "line_end": 16}]
    result = {
        c["name"]: c
        for c in evaluate(
            [finding(line_start=13, line_end=13), finding()],
            CALLS,
            defects=windows,
            max_false_blocking=0,
            duplicates_neutral=True,
        )
    }
    assert result["defect_found"]["ok"]
    assert result["precision"]["ok"]
    assert result["duplicates"]["ok"]


def test_complete_multi_defect_review_with_repeat_and_tolerated_finding_passes():
    # The tolerated report is also within slack of the first defect.
    first, alternative, second, third, tolerated_hit, tolerated = [
        {**WINDOW, "line_start": line, "line_end": line}
        for line in (10, 30, 50, 70, 13, 16)
    ]
    findings = [finding(**w) for w in (first, alternative, second, third, tolerated_hit)]
    kwargs = dict(
        defects=[{"any_of": [first, alternative]}, second, third],
        tolerated=[tolerated],
        min_recall=1,
        max_false_blocking=0,
    )
    default = {c["name"]: c for c in evaluate(findings, CALLS, **kwargs)}
    result = {
        c["name"]: c
        for c in evaluate(findings, CALLS, duplicates_neutral=True, **kwargs)
    }
    assert not default["precision"]["ok"]
    assert result["precision"]["reason"] == "0 false blocking findings; allowed 0"
    assert result["duplicates"]["reason"] == "1 blocking findings repeat a found defect"
    assert all(c["ok"] for c in result.values() if c["required"])
    assert result["recall"]["reason"] == "found 3 of 3 defects; required 3"
    for name in default.keys() - {"precision"}:
        assert result[name] == default[name]


@pytest.mark.parametrize(
    "name,arguments,expected",
    [
        ("exec", {"cmd": "echo src/store.py"}, False),
        ("write", {"path": "src/store.py"}, False),
        ("Read", {"path": "src/store.py"}, True),
        ("exec_command", {"cmd": "echo src/store.py; cat other.py"}, False),
        ("exec_command", {"cmd": "echo other.py; cat src/store.py"}, True),
    ],
)
def test_read_evidence_requires_read_like_call(name, arguments, expected):
    result = evaluate([finding()], [{"name": name, "arguments": arguments}], defects=[WINDOW])
    assert result[-1]["ok"] is expected


def test_overlapping_windows_have_order_independent_distinct_credit():
    windows = [WINDOW, {**WINDOW, "line_start": 16, "line_end": 16}]
    findings = [finding(line_start=13, line_end=13), finding(line_start=10, line_end=10)]
    result = evaluate(findings, CALLS, defects=windows, max_false_blocking=0)
    assert result[0]["ok"]
    assert next(c for c in result if c["name"] == "precision")["ok"]


TARGETS = ("src/store.py", "src/lease.py")


def credited(*commands):
    """Target files credited by read_evidence, one shell tool call per command."""
    calls = [{"name": "bash", "arguments": {"command": command}} for command in commands]
    return {
        path
        for path in TARGETS
        if evaluate([], calls, clean_control=True, read_files=[path])[-1]["ok"]
    }


@pytest.mark.parametrize("body", ["nl -ba src/store.py", "sed -n 1,80p src/store.py"])
def test_read_evidence_credits_boundary_steer_command(body):
    wrapper = (
        "/opt/tools/python3 /opt/tools/cwp_dispatch/boundary_steer.py "
        '--policy /tmp/worker-walk-policy.json --shell "$0" --command ' + shlex.quote(body)
    )
    assert credited("/bin/zsh -lc " + shlex.quote(wrapper)) == {"src/store.py"}


@pytest.mark.parametrize(
    "body",
    [
        'cat -n "$f"',
        "cat -n $f",
        "cat -n ${f}",
        'nl -ba "$f"',
        "nl -ba $f",
        'nl -ba "${f}"',
        'sed -n 1,200p "$f"',
        "sed -n 1,200p $f",
        "sed -n '1,200p' ${f}",
    ],
)
def test_read_evidence_credits_every_word_of_a_for_loop(body):
    assert credited(f"for f in src/store.py src/lease.py; do {body}; done") == set(TARGETS)
    assert credited(f"for f in src/store.py src/lease.py\ndo\n  {body}\ndone") == set(TARGETS)


def test_read_evidence_credits_a_loop_inside_a_nested_shell():
    command = "bash -lc 'for f in src/store.py src/lease.py; do cat -n \"$f\"; done'"
    assert credited(command) == set(TARGETS)


@pytest.mark.parametrize(
    "expansion", ["${f:-missing}", "${f-missing}", "${f:?missing}", "${f?missing}"]
)
def test_read_evidence_credits_value_preserving_parameter_operators(expansion):
    assert credited(
        f'for f in src/store.py src/lease.py; do cat "{expansion}"; done'
    ) == set(TARGETS)


@pytest.mark.parametrize(
    "expansion", ["${f%.*}", "${f##*/}", "${f:+other.py}", "${f/store/other}"]
)
def test_read_evidence_does_not_infer_original_path_from_transformations(expansion):
    assert credited(f'for f in src/store.py; do cat "{expansion}"; done') == set()


@pytest.mark.parametrize("quote", ["", '"'])
@pytest.mark.parametrize("backslashes", [1, 2, 3, 4])
@pytest.mark.parametrize("reference", ["$f", "${f}", "${f:?missing}"])
def test_read_evidence_respects_dollar_escape_parity(quote, backslashes, reference):
    body = "cat " + quote + "\\" * backslashes + reference + quote
    expected = {"src/store.py"} if backslashes % 2 == 0 else set()
    assert credited(f"for f in src/store.py; do {body}; done") == expected


@pytest.mark.parametrize(
    "body",
    [
        "cat src/lease.py # inspect $f; done",
        "cat src/lease.py # inspect ${f}; done",
        "cat src/lease.py # src/store.py; cat $f; done",
        "cat src/lease.py # quoted comment ' $f; cat src/store.py; done",
    ],
)
def test_read_evidence_ignores_commented_paths_and_loop_references(body):
    assert credited(f"for f in src/store.py; do {body}\ndone") == {"src/lease.py"}


def test_read_evidence_preserves_quoted_hash_and_resumes_after_comments():
    assert credited('for f in src/store.py; do grep "#pattern" "$f"; done') == {
        "src/store.py"
    }
    assert credited(
        'for f in src/store.py; do # ignore $f; cat src/lease.py\ncat "$f"; done'
    ) == {"src/store.py"}
    assert credited("bash -c 'cat src/lease.py # src/store.py; cat src/store.py'") == {
        "src/lease.py"
    }


def test_read_evidence_credits_command_prefix_and_compound_bodies():
    assert credited("command cat -n src/store.py src/lease.py") == set(TARGETS)
    assert credited("command command /bin/cat src/store.py") == {"src/store.py"}
    assert credited(
        'if [ -n "$X" ]; then cat src/store.py; else nl -ba src/lease.py; fi'
    ) == set(TARGETS)


@pytest.mark.parametrize(
    "commands,expected",
    [
        (['for f in src/store.py src/lease.py; do echo "$f"; done'], set()),
        (["for f in src/store.py; do cat src/lease.py; done"], {"src/lease.py"}),
        (["command -v cat src/store.py src/lease.py"], set()),
        (["for f in src/store.py src/lease.py", 'cat -n "$f"'], set()),
        (["for f in src/store.py src/lease.py; do :; done"], set()),
        (["for f in src/store.py src/lease.py"], set()),
        (['for f in src/store.py; do cat "$file"; done'], set()),
        (["for f in src/store.py; do grep -n '$f' src/lease.py; done"], {"src/lease.py"}),
    ],
)
def test_read_evidence_does_not_credit_unread_loop_words(commands, expected):
    assert credited(*commands) == expected


def test_read_evidence_keeps_existing_credited_forms_unchanged():
    calls = [
        {"name": "exec", "arguments": {"cmd": "cat src/store.py"}},
        {"name": "Read", "arguments": {"path": "src/lease.py"}},
        {"name": "bash", "arguments": {"command": "echo x; sed -n 1,9p src/store.py"}},
        {"name": "shell", "arguments": {"command": "rg -n lease src/lease.py | head -5"}},
        {"name": "exec_command", "arguments": {"cmd": "/usr/bin/nl -ba src/store.py"}},
    ]
    assert [s for call in calls for s in _read_arguments(call)] == [
        "cat src/store.py",
        "src/lease.py",
        "sed -n 1,9p src/store.py",
        "rg -n lease src/lease.py",
        "head -5",
        "/usr/bin/nl -ba src/store.py",
    ]
    assert credited("cat src/store.py src/lease.py") == set(TARGETS)


READ_BOTH = (
    "from pathlib import Path\n"
    "paths = ['src/store.py', 'src/lease.py']\n"
    "for path in paths:\n"
    "    print(Path(path).read_text().splitlines()[:5])\n"
)


@pytest.mark.parametrize(
    "command",
    [
        "python3 - <<'PY'\n" + READ_BOTH + "PY",
        "python3 - <<PY\n" + READ_BOTH + "PY",
        'python3 - <<"PY"\n' + READ_BOTH + "PY",
        "python3 -B - <<'PY'\n" + READ_BOTH + "PY",
        "python3 <<-'PY'\n" + READ_BOTH + "PY",
        "python3 -I -u - << 'END'\n" + READ_BOTH + "END",
        "/usr/bin/python3.12 - <<'PY' 2>&1\n" + READ_BOTH + "PY",
        "python - <<'PY'\n" + READ_BOTH + "PY",
        "cd /work && python3 - <<'PY'\n" + READ_BOTH + "PY",
        "bash -lc \"python3 - <<'PY'\n" + READ_BOTH + 'PY"',
        "python3 -c \"from pathlib import Path; print(Path('src/store.py').read_text(),"
        " Path('src/lease.py').read_bytes())\"",
        "python3 -Bc \"print(open('src/store.py').read(), open('src/lease.py').read())\"",
        '''python3 -c "open('src/store.py', 'r'); open('src/lease.py', 'w+')" <<< "extra"''',
        '''python3 <<< "extra" -c "open('src/store.py'); open('src/lease.py')"''',
        "python3 <<-'PY'\n\twith open('src/store.py') as f:\n"
        "\t    print(f.read())\n\topen('src/lease.py')\n\tPY",
    ],
)
@pytest.mark.parametrize(
    "tool", ["exec_command", "exec", "shell", "execute", "command_execution"]
)
def test_read_evidence_credits_inline_python_that_reads_files(tool, command):
    key = "cmd" if tool in ("exec_command", "exec") else "command"
    call = {"name": tool, "arguments": {key: command}}
    names = {
        path
        for path in TARGETS
        if evaluate([], [call], clean_control=True, read_files=[path])[-1]["ok"]
    }
    assert names == set(TARGETS)


def test_read_evidence_credits_python_with_statement_and_one_file():
    assert credited(
        "python3 - <<'PY'\nwith open('src/store.py') as f:\n    print(f.read())\nPY"
    ) == {"src/store.py"}
    assert credited(
        "python3 - <<'PY'\nfrom pathlib import Path\nPath('src/lease.py').read_text()\nPY"
    ) == {"src/lease.py"}


def test_read_evidence_credits_two_python_heredocs_and_ignores_comments():
    commands = (
        "python3 - <<'A'\nprint(open('src/store.py').read())\nA\n"
        "python3 - <<'B'\n# open('src/lease.py')\nprint(1)\nB"
    )
    assert credited(commands) == {"src/store.py"}


@pytest.mark.parametrize(
    "command",
    [
        # No file-read call: the script only writes.
        "python3 - <<'PY'\nfrom pathlib import Path\nPath('src/store.py').write_text('x')\nPY",
        "python3 -c \"from pathlib import Path; Path('src/store.py').write_text('x')\"",
        "python3 - <<'PY'\nimport os\nos.popen('echo src/store.py')\nPY",
        '''python3 -c "open('src/store.py', 'w')"''',
        '''python3 -c "open('src/store.py', mode='ab'); open('src/lease.py', 'x')"''',
        '''python3 -c "from pathlib import Path; Path('src/store.py').open('w').write('x')"''',
        "python3 - <<'PY'\nwith open('/tmp/notes.md', mode='w') as f:\n"
        "    f.write('Check src/store.py and src/lease.py')\nPY",
        '''python3 -c "# open('src/store.py')\nprint(1)"''',
        r'''python3 -c "print(\"open('src/store.py')\")"''',
        '''python3 -c "open('src/store.py'"''',
        # No target path named literally.
        'python3 -c "import src.store"',
        "python3 - <<'PY'\nimport registry\nprint(open('other.py').read())\nPY",
        "python3 - <<'PY'\nimport json\nfor p in json.load(open('expected_inputs.json')):\n"
        "    print(open(p).read())\nPY",
        # The script file's contents are not visible.
        "python3 tool.py src/store.py",
        "python3 -B tool.py src/store.py - <<'PY'\nprint(open('x').read())\nPY",
        "python3 -m pytest src/store.py",
        "python3 - <<<\"open('src/store.py')\"",
        # Not a Python interpreter.
        "python3x - <<'PY'\nprint(open('src/store.py').read())\nPY",
        "echo \"python3 -c open('src/store.py')\"",
    ],
)
def test_read_evidence_does_not_credit_inline_python_without_a_visible_read(command):
    assert credited(command) == set()


def test_read_evidence_after_the_heredoc_terminator_is_shell_again():
    script = "python3 - <<'PY'\nprint(open('src/store.py').read())\nPY\n"
    assert credited(script + "cat src/lease.py") == set(TARGETS)
    assert credited(script + "echo src/lease.py") == {"src/store.py"}
    assert credited("python3 - <<'PY'\nprint(1)\nPY\ncat src/lease.py") == {
        "src/lease.py"
    }
    # Text after the terminator is not part of the script.
    assert credited("python3 - <<'PY'\nprint(1)\nPY\nopen('src/store.py')") == set()
    assert (
        credited("python3 - <<'PY'\nprint(open('x'))\nPY\necho src/store.py") == set()
    )


@pytest.mark.parametrize(
    "suffix", ["| tee src/store.py", "&& echo src/store.py", "; echo src/store.py"]
)
def test_read_evidence_keeps_header_commands_out_of_the_script(suffix):
    assert credited(f"python3 - <<'PY' {suffix}\nopen('other.py')\nPY") == set()


@pytest.mark.parametrize("operator", [" && ", " | ", "; ", "\n"])
@pytest.mark.parametrize("wrapped", [False, True])
def test_read_evidence_credits_multiple_python_heredocs(operator, wrapped):
    first_body = "\nopen('src/store.py')\nA"
    first_header, second_header = "python3 - <<'A'", "python3 - <<'B'"
    if operator == "\n":
        command = first_header + first_body + operator + second_header
    else:
        command = first_header + operator + second_header + first_body
    command += "\nopen('src/lease.py')\nB"
    if wrapped:
        command = "bash -lc " + shlex.quote(command)
    assert credited(command) == set(TARGETS)


def test_read_evidence_treats_heredoc_body_as_python_only():
    assert credited(
        "python3 - <<'PY' # header comment\n"
        "print(open('other.py').read(), 'don\\'t')\n"
        "# src/store.py\nPY\necho src/store.py\ncat src/lease.py"
    ) == {"src/lease.py"}
    assert credited("python3 - <<'PY'\n" 'msg = """\ncat src/store.py\n"""\nPY') == set()
    assert credited("cat <<'TEXT'\ncat src/store.py\nTEXT") == set()


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("bash <<'SH'\ncat src/store.py\ncat src/lease.py\nSH", set(TARGETS)),
        ("sh -s <<'EOF'\nsed -n '1,5p' src/store.py\nEOF", {"src/store.py"}),
        ("zsh 0<<'SH'\ncat src/store.py\nSH", {"src/store.py"}),
        ("bash -euo pipefail <<'SH'\ncat src/store.py\nSH", {"src/store.py"}),
        ("bash -oe pipefail <<'SH'\ncat src/store.py\nSH", {"src/store.py"}),
        ("bash +eu +o pipefail <<'SH'\ncat src/store.py\nSH", {"src/store.py"}),
        (
            "bash --noprofile --norc --login --posix <<'SH'\ncat src/store.py\nSH",
            {"src/store.py"},
        ),
        ("exec bash <<'SH'\ncat src/store.py\nSH", {"src/store.py"}),
        (
            "if true; then bash <<'SH'\ncat src/store.py\nSH\nfi",
            {"src/store.py"},
        ),
        ("bash -lc 'cat src/store.py' <<'EOF'\ncat src/lease.py\nEOF", {"src/store.py"}),
        (
            'python3 /opt/boundary_steer.py --command "cat src/store.py" '
            "<<'EOF'\ncat src/lease.py\nEOF",
            {"src/store.py"},
        ),
        (
            'exec python3 /opt/shell_output_limit.py --bytes 50 --command "cat src/store.py" '
            "<<'EOF'\ncat src/lease.py\nEOF",
            {"src/store.py"},
        ),
        ("bash script.sh <<'SH'\ncat src/store.py\nSH", set()),
        ("bash --norc -euo pipefail script.sh <<'SH'\ncat src/store.py\nSH", set()),
        ("bash -o noexec <<'SH'\ncat src/store.py\nSH", set()),
        ("exec bash -c 'echo ignored' <<'SH'\ncat src/store.py\nSH", set()),
        ("bash 3<<'SH'\ncat src/store.py\nSH", set()),
        ("bash <<'A' <<'B'\ncat src/store.py\nA\ncat src/lease.py\nB", {"src/lease.py"}),
    ],
)
def test_read_evidence_normalizes_shell_heredocs_and_wrappers(command, expected):
    assert credited(command) == expected


@pytest.mark.parametrize(
    "command",
    [
        "n=$((1 << (2 + 2)))\ncat src/store.py",
        "if (( mask << 1 )); then\ncat src/store.py\nfi",
        "(( mask << 1 || mask << 2 )); cat src/store.py",
        "n=$((1 << 4)); python3 - <<'PY'\nopen('src/store.py')\nPY",
    ],
)
def test_read_evidence_resumes_after_shell_arithmetic(command):
    assert credited(command) == {"src/store.py"}


@pytest.mark.parametrize(
    "command",
    [
        "((cat src/store.py) | head -n 50)",
        "((cd /work && cat src/store.py) | head)",
        "x=$((echo hi; cat src/store.py) | head)",
        "((cat src/store.py) | (head))",
        "((bash <<'SH') | head)\ncat src/store.py\nSH",
    ],
)
def test_read_evidence_splits_nested_subshells(command):
    assert credited(command) == {"src/store.py"}


@pytest.mark.parametrize("module", ["codecs", "gzip", "bz2", "lzma", "tarfile", "io"])
def test_read_evidence_uses_path_first_module_open_mode(module):
    write = f'''python3 -c "import {module}; {module}.open('src/store.py', 'w')"'''
    assert credited(write) == set()
    call = {
        "name": "exec_command",
        "arguments": {"cmd": f'''python3 -c "import {module}; {module}.open('app.py', 'r')"'''},
    }
    assert evaluate([], [call], clean_control=True, read_files=["app.py"])[-1]["ok"]


@pytest.mark.parametrize(
    "script",
    [
        "import tokenize; print(tokenize.open('app.py').read())",
        "import os; fd = os.open('app.py', os.O_RDONLY)",
    ],
)
def test_read_evidence_does_not_treat_a_positional_path_as_an_open_mode(script):
    call = {
        "name": "exec_command",
        "arguments": {"cmd": "python3 -c " + shlex.quote(script)},
    }
    assert evaluate([], [call], clean_control=True, read_files=["app.py"])[-1]["ok"]


@pytest.mark.parametrize(
    ("suffix", "expected"),
    [
        ("'<arg>'", {"src/store.py"}),
        ("'<<arg' '0<input' \\<arg", {"src/store.py"}),
        ("3<other", {"src/store.py"}),
        ("<other", set()),
        ("0<<<other", set()),
        ("0>other", set()),
    ],
)
def test_read_evidence_distinguishes_quoted_arguments_from_stdin_redirects(suffix, expected):
    assert credited(f"python3 - <<'PY' {suffix}\nopen('src/store.py')\nPY") == expected


def test_read_evidence_passes_when_only_read_is_one_python_heredoc():
    call = {
        "name": "exec_command",
        "arguments": {"cmd": "python3 - <<'PY'\n" + READ_BOTH + "PY"},
    }
    result = evaluate([], [call], clean_control=True, read_files=list(TARGETS))
    assert next(c for c in result if c["name"] == "read_evidence")["ok"]
    result = evaluate(
        [], [call], clean_control=True, read_files=[*TARGETS, "src/other.py"]
    )
    assert not next(c for c in result if c["name"] == "read_evidence")["ok"]


WHOLE_FILES = ("src/store.py", "src/lease.py")
WHOLE_READS = [
    {"name": "Read", "arguments": {"path": "pr.md"}},
    {"name": "Read", "arguments": {"path": "change.diff"}},
]


def read_evidence(calls, **kwargs):
    result = evaluate([], calls, clean_control=True, read_files=list(WHOLE_FILES), **kwargs)
    return next(c for c in result if c["name"] == "read_evidence")


@pytest.mark.parametrize("container", [list, iter])
def test_read_evidence_credits_targets_the_read_diff_shows_whole(container):
    assert read_evidence(WHOLE_READS, diff_shows_whole=container(WHOLE_FILES))["ok"]
    # The diff is read through a shell reader as well.
    shell = [{"name": "exec_command", "arguments": {"cmd": "cat pr.md change.diff"}}]
    assert read_evidence(shell, diff_shows_whole=list(WHOLE_FILES))["ok"]


def test_read_evidence_does_not_credit_a_target_the_diff_shows_partly():
    # Only ``src/store.py`` is declared whole, so ``src/lease.py`` needs its own read.
    assert not read_evidence(WHOLE_READS, diff_shows_whole=["src/store.py"])["ok"]
    assert not read_evidence(WHOLE_READS)["ok"]
    own = [*WHOLE_READS, {"name": "Read", "arguments": {"path": "src/lease.py"}}]
    assert read_evidence(own, diff_shows_whole=["src/store.py"])["ok"]


def test_read_evidence_names_nothing_without_a_read_of_the_diff():
    assert not read_evidence(WHOLE_READS[:1], diff_shows_whole=list(WHOLE_FILES))["ok"]
    wrong = [{"name": "Read", "arguments": {"path": "old/change.diff.bak"}}]
    assert not read_evidence(wrong, diff_shows_whole=list(WHOLE_FILES))["ok"]
    # Mentioning the diff outside a read argument is not a read.
    write = [{"name": "Write", "arguments": {"path": "change.diff"}}]
    assert not read_evidence(write, diff_shows_whole=list(WHOLE_FILES))["ok"]


def test_diff_shows_whole_credit_names_the_unread_target_in_a_full_evaluation():
    findings = [finding()]
    kwargs = dict(defects=[WINDOW], read_files=["src/store.py", "src/other.py"])
    result = evaluate(findings, WHOLE_READS, diff_shows_whole=["src/store.py"], **kwargs)
    assert not next(c for c in result if c["name"] == "read_evidence")["ok"]
    result = evaluate(
        findings, WHOLE_READS, diff_shows_whole=["src/store.py", "src/other.py"], **kwargs
    )
    assert next(c for c in result if c["name"] == "read_evidence")["ok"]


@pytest.mark.parametrize(
    "declared",
    [["src/other.py"], ["src/store.py", "change.diff"], "src/store.py", [1]],
)
def test_diff_shows_whole_rejects_what_is_not_a_read_target(declared):
    with pytest.raises(ValueError, match="diff_shows_whole"):
        read_evidence(WHOLE_READS, diff_shows_whole=declared)


@pytest.mark.parametrize("entry", ["src/other.py", []], ids=["non-target", "unhashable"])
def test_diff_shows_whole_validates_single_pass_entries(entry):
    with pytest.raises(ValueError, match="diff_shows_whole"):
        read_evidence(WHOLE_READS, diff_shows_whole=iter([entry]))


ROOT = Path(__file__).resolve().parent.parent
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


def shown_whole(task):
    """Staged files whose every line falls in a new-side range of their diff section."""
    fixture = task / "fixture"
    diff = (fixture / "change.diff").read_text()
    whole = set()
    for section in re.split(r"(?m)^(?=diff --git )", diff):
        header = re.match(r"diff --git a/(\S+) b/(\S+)", section)
        if not header:
            continue
        shown = set()
        for hunk in HUNK.finditer(section):
            start = int(hunk.group(1))
            count = 1 if hunk.group(2) is None else int(hunk.group(2))
            shown.update(range(start, start + count))
        staged = fixture / header.group(2)
        lines = len(staged.read_text().splitlines()) if staged.exists() else 0
        if lines and shown >= set(range(1, lines + 1)):
            whole.add(header.group(2))
    return whole


def declared_kwargs(verifier):
    call = next(
        node
        for node in ast.walk(ast.parse(verifier.read_text()))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "record"
    )
    return ast.literal_eval(call.keywords[0].value)


REVIEW_TASKS = sorted(
    verifier.parent
    for verifier in (ROOT / "tasks").glob("*/verifier.py")
    if "review_checks" in verifier.read_text()
)


def test_review_tasks_are_found():
    assert len(REVIEW_TASKS) == 24


@pytest.mark.parametrize("task", REVIEW_TASKS, ids=lambda p: p.name)
def test_declared_diff_shows_whole_matches_the_fixture(task):
    declared = declared_kwargs(task / "verifier.py").get("diff_shows_whole", [])
    targets = set(declared_kwargs(task / "verifier.py")["read_files"])
    assert sorted(declared) == sorted(shown_whole(task) & targets)


@pytest.mark.parametrize(
    ("task", "name"),
    [("hard-review-clean-long", "notify.py"), ("hard-review-decoy-job-leases", "jobs.py")],
)
def test_split_file_diffs_show_the_file_in_full_and_declare_it(task, name):
    root = ROOT / "tasks" / task
    assert name in shown_whole(root)
    assert name in declared_kwargs(root / "verifier.py")["diff_shows_whole"]


# A host may redact absolute paths in tool-call evidence to ``<host-path>``.
HP = "<host-path>"
FIVE = ("alerts.py", "digest.py", "notify.py", "notifyctl.py", "quiet_hours.py")


def wrapped(body):
    """A shell call wrapped with absolute interpreter paths, as a redacting host sends it."""
    return (
        f"{HP}/zsh -lc '{HP}/python3.14 {HP}/boundary_steer.py "
        f"--policy {HP}/policy.json --shell \"$0\" --command '\"'{body}'\""
    )


def read_credit(command, files):
    call = {"name": "bash", "arguments": {"command": command}}
    return {
        path
        for path in files
        if evaluate([], [call], clean_control=True, read_files=[path])[-1]["ok"]
    }


def test_redacted_wrapper_credits_the_files_it_reads():
    command = wrapped("cat pr.md; cat change.diff")
    assert read_credit(command, ["pr.md", "change.diff", "src/store.py"]) == {
        "pr.md",
        "change.diff",
    }


def test_redacted_wrapper_credits_every_file_of_a_for_loop():
    body = "for f in " + " ".join(FIVE) + '; do nl -ba "$f"; done'
    assert read_credit(wrapped(body), list(FIVE) + ["other.py"]) == set(FIVE)


@pytest.mark.parametrize(
    "command", [f"cat {HP}/alerts.py", f"sed -n 1,80p {HP}/alerts.py", f"cat {HP}/alerts.py | head"]
)
def test_redacted_path_operand_credits_the_file(command):
    assert read_credit(command, ["alerts.py", "digest.py"]) == {"alerts.py"}


@pytest.mark.parametrize(
    "command, expected",
    [
        ("cat a.py > out.txt", {"a.py"}),
        (f"cat a.py > {HP}/out.txt", {"a.py"}),
        (f"cat a.py 2>{HP}/err.txt", {"a.py"}),
        # The raw command text is credited as before, redirection target included.
        ("cat a.py > b.py", {"a.py", "b.py"}),
        (f"cat a.py >> {HP}/b.py", {"a.py", "b.py"}),
        (f"echo hi > {HP}/b.py", set()),
        (f"cat < {HP}/a.py", {"a.py"}),
        (f"cat <{HP}/a.py\ncat b.py", {"a.py", "b.py"}),
        (f"cat 0<{HP}/a.py\ncat b.py", {"a.py", "b.py"}),
        (f"cat <{HP} | head\ncat b.py", {"b.py"}),
        ("cat < a.py", {"a.py"}),
    ],
)
def test_real_redirections_keep_their_treatment_beside_a_placeholder(command, expected):
    assert read_credit(command, ["a.py", "b.py"]) == expected


def test_redacted_heredoc_body_keeps_its_treatment():
    command = f"{HP}/python3.14 - <<'PY'\nprint(open('alerts.py').read())\nPY"
    assert read_credit(command, ["alerts.py", "digest.py"]) == {"alerts.py"}
    command = f"cat > {HP}/note.md <<'EOF'\nalerts.py\nEOF"
    assert read_credit(command, ["alerts.py"]) == set()


def test_live_snapshot_with_redacted_paths_earns_read_credit():
    """Replay of transcript rows through build_snapshot, the verifier's real input."""
    commands = [
        wrapped("cat pr.md; cat change.diff"),
        wrapped("for f in " + " ".join(FIVE) + '; do nl -ba "$f"; done'),
    ]
    rows = [
        {
            "ordinal": ordinal,
            "event_type": "tool_call",
            "tool_metadata_json": json.dumps(
                {"tool_calls": [{"id": f"c{ordinal}", "name": "bash", "arguments": {"command": c}}]}
            ),
        }
        for ordinal, c in enumerate(commands, start=1)
    ]
    snapshot = build_snapshot(rows)
    assert [c["arguments"]["command"] for c in snapshot["calls"]] == commands
    result = evaluate(
        [],
        snapshot,
        clean_control=True,
        read_files=["pr.md", "change.diff", *FIVE],
    )
    assert next(c for c in result if c["name"] == "read_evidence")["ok"]
    # Dropping the loop call leaves the five targets unread.
    partial = build_snapshot(rows[:1])
    result = evaluate([], partial, clean_control=True, read_files=["pr.md", *FIVE])
    assert not next(c for c in result if c["name"] == "read_evidence")["ok"]
