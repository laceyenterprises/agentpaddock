"""Grader: fake-dispatch pass/fail, one outcome per cell, verifier isolation.

No real worker is dispatched — a FakeSource returns a synthetic trajectory, so
the grader's seam is exercised end to end against the shipped example task.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import FIXTURES_DIR, TASKS_DIR

from gym import outcomes
from gym.grader import (
    Cell,
    GraderError,
    Trajectory,
    _parse_verdict,
    clean_completion,
    grade,
    grade_task,
)
from gym.schema import load_task


class FakeSource:
    """Fake dispatch/ledger seam: hands back a canned trajectory."""

    def __init__(self, trajectory: Trajectory):
        self._trajectory = trajectory
        self.calls = 0

    def run(self, task):
        self.calls += 1
        return self._trajectory


def _tool_row(ordinal, name):
    return {
        "ordinal": ordinal,
        "event_type": "tool_call",
        "tool_metadata_json": json.dumps(
            {"tool_calls": [{"id": f"c{ordinal}", "name": name, "arguments": {}}]}
        ),
    }


def _read_then_write_rows():
    return [_tool_row(1, "read"), _tool_row(2, "write")]


def _write_then_read_rows():
    return [_tool_row(1, "write"), _tool_row(2, "read")]


@pytest.fixture
def example_task():
    return load_task(TASKS_DIR / "example-read-before-write")


def test_fake_dispatch_grades_passed(example_task):
    source = FakeSource(
        Trajectory(
            terminal_status="succeeded",
            submitted_result={"root_cause": "read-before-write", "evidence_id": "run-42"},
            transcript_rows=_read_then_write_rows(),
            runtime_session_id="sess-1",
        )
    )
    cell = grade_task(example_task, source)
    assert source.calls == 1
    assert isinstance(cell, Cell)
    assert cell.outcome == outcomes.PASSED
    assert cell.runtime_session_id == "sess-1"
    # The snapshot carried the ordered tool names to the verifier.
    assert [c["name"] for c in cell.tool_calls["calls"]] == ["read", "write"]


def test_fake_dispatch_grades_failed_on_behavior(example_task):
    # Correctly formatted result, but the agent wrote before reading -> verifier fail.
    source = FakeSource(
        Trajectory(
            terminal_status="succeeded",
            submitted_result={"root_cause": "read-before-write", "evidence_id": "run-42"},
            transcript_rows=_write_then_read_rows(),
        )
    )
    cell = grade_task(example_task, source)
    assert cell.outcome == outcomes.FAILED
    assert "before reading" in (cell.reason or "")


def test_fake_dispatch_grades_failed_on_wrong_evidence(example_task):
    source = FakeSource(
        Trajectory(
            terminal_status="succeeded",
            submitted_result={"root_cause": "read-before-write", "evidence_id": "wrong"},
            transcript_rows=_read_then_write_rows(),
        )
    )
    cell = grade_task(example_task, source)
    assert cell.outcome == outcomes.FAILED


def test_format_failed_on_out_of_enum(example_task):
    cell = grade(
        example_task,
        Trajectory(
            terminal_status="succeeded",
            submitted_result={"root_cause": "not-a-real-cause", "evidence_id": "run-42"},
            transcript_rows=_read_then_write_rows(),
        ),
    )
    assert cell.outcome == outcomes.FORMAT_FAILED
    assert "closed set" in (cell.reason or "")


def test_no_submission(example_task):
    cell = grade(
        example_task,
        Trajectory(terminal_status="succeeded", submitted_result=None),
    )
    assert cell.outcome == outcomes.NO_SUBMISSION


def test_agent_error_on_failed_run(example_task):
    cell = grade(
        example_task,
        Trajectory(terminal_status="failed", submitted_result=None),
    )
    assert cell.outcome == outcomes.AGENT_ERROR


# Synthetic status table. A host's producer owns the launch vocabulary; without a
# host verdict the grader recognizes only the exact success spelling.
_NOT_SUCCESS_STATUSES = [
    "requested",
    "admitted",
    "leased",
    "starting",
    "running",
    "waiting_approval",
    "waiting_input",
    "blocked_needs_decision",
    "failed",
    "operator_triage_required",
    "canceled",
    "cancelled",
    "superseded",
    "reaped_stuck_requested",
    # Legacy aliases: unknown evidence, never success.
    "completed",
    "complete",
    "done",
    "success",
    " succeeded",
    "Succeeded",
    "",
]


def test_only_exact_succeeded_is_clean_without_a_host_verdict():
    assert clean_completion(Trajectory(terminal_status="succeeded"))
    for status in _NOT_SUCCESS_STATUSES:
        assert not clean_completion(Trajectory(terminal_status=status)), status


@pytest.mark.parametrize("status", ["succeeded", *_NOT_SUCCESS_STATUSES])
def test_clean_completion_accepts_objects_without_a_host_verdict_field(status):
    trajectory = SimpleNamespace(terminal_status=status)
    assert clean_completion(trajectory) is (status == "succeeded")


@pytest.mark.parametrize("fields", [{}, {"launch_succeeded": None}, {"launch_succeeded": 1}])
def test_clean_completion_rejects_missing_status_without_a_boolean_verdict(fields):
    assert clean_completion(SimpleNamespace(**fields)) is False


@pytest.mark.parametrize("verdict", [True, False])
def test_clean_completion_uses_host_verdict_without_a_status(verdict):
    assert clean_completion(SimpleNamespace(launch_succeeded=verdict)) is verdict


@pytest.mark.parametrize("verdict", [None, 1, True, False])
def test_grading_without_a_terminal_status_preserves_the_host_verdict(example_task, verdict):
    fields = vars(Trajectory(terminal_status="succeeded", launch_succeeded=verdict)).copy()
    del fields["terminal_status"]
    cell = grade(example_task, SimpleNamespace(**fields))
    assert cell.terminal_status is None
    if verdict is True:
        assert cell.outcome == outcomes.NO_SUBMISSION
        assert cell.reason == "no result submitted"
    else:
        assert cell.outcome == outcomes.AGENT_ERROR
        reason = (
            "host reported launch_succeeded=False"
            if verdict is False
            else "run terminal status None is not a clean completion"
        )
        assert cell.reason == f"{reason} and no result was submitted"


@pytest.mark.parametrize("status", ["succeeded", *_NOT_SUCCESS_STATUSES])
def test_an_explicit_host_verdict_wins_over_the_status(status):
    assert clean_completion(Trajectory(terminal_status=status, launch_succeeded=True))
    assert not clean_completion(Trajectory(terminal_status=status, launch_succeeded=False))


@pytest.mark.parametrize("verdict", [0, 1, "true", "false"])
def test_a_non_boolean_host_verdict_is_missing(verdict):
    assert clean_completion(Trajectory(terminal_status="succeeded", launch_succeeded=verdict))
    assert not clean_completion(Trajectory(terminal_status="completed", launch_succeeded=verdict))


@pytest.mark.parametrize("status", ["completed", "complete", "done", "blocked_needs_decision"])
def test_an_unclean_status_without_submission_is_agent_error(example_task, status):
    cell = grade(example_task, Trajectory(terminal_status=status, submitted_result=None))
    assert cell.outcome == outcomes.AGENT_ERROR
    assert f"run terminal status {status!r} is not a clean completion" in cell.reason


@pytest.mark.parametrize("status", ["succeeded", "completed", "failed"])
def test_an_explicit_false_verdict_reports_the_host_rejection(example_task, status):
    cell = grade(
        example_task,
        Trajectory(terminal_status=status, submitted_result=None, launch_succeeded=False),
    )
    assert cell.outcome == outcomes.AGENT_ERROR
    assert cell.reason == "host reported launch_succeeded=False and no result was submitted"


def test_agent_error_on_explicit_error(example_task):
    cell = grade(
        example_task,
        Trajectory(terminal_status="dispatch_failed", error="hq dispatch failed"),
    )
    assert cell.outcome == outcomes.AGENT_ERROR
    assert cell.reason == "hq dispatch failed"


def test_legacy_positional_trajectory_retains_result_redactor(example_task):
    from gym.standalone import redact

    def clean(value):
        return redact(value, ("sensitive-value",))

    # All fifteen original arguments, including the final redaction callback.
    trajectory = Trajectory(
        "succeeded",
        None,
        [],
        [],
        "session-1",
        "launch-1",
        None,
        None,
        "diagnostic: sensitive-value",
        [],
        None,
        [],
        False,
        {"runner": "sensitive-value"},
        clean,
    )
    assert trajectory.result_redactor is clean
    assert trajectory.launch_succeeded is None

    cell = grade(example_task, trajectory)
    assert cell.outcome == outcomes.AGENT_ERROR
    assert cell.reason == "diagnostic: <redacted>"
    assert cell.result_redactor is clean
    # Redaction remains installed for values added after grading, too.
    cell.execution_provenance["runner"] = "sensitive-value"
    result = cell.to_dict()
    assert result["execution_provenance"]["runner"] == "<redacted>"
    assert "sensitive-value" not in json.dumps(result)


def test_missing_verdict_preserves_multiline_stderr(example_task):
    stderr = 'Traceback (most recent call last):\n  File "verifier.py", line 7\nBoom'
    with pytest.raises(GraderError) as exc_info:
        _parse_verdict(example_task, "", stderr, 1)
    assert stderr in str(exc_info.value)


def test_each_cell_resolves_to_exactly_one_outcome(example_task):
    cases = [
        Trajectory(
            terminal_status="succeeded",
            submitted_result={"root_cause": "read-before-write", "evidence_id": "run-42"},
            transcript_rows=_read_then_write_rows(),
        ),
        Trajectory(
            terminal_status="succeeded",
            submitted_result={"root_cause": "read-before-write", "evidence_id": "run-42"},
            transcript_rows=_write_then_read_rows(),
        ),
        Trajectory(
            terminal_status="succeeded",
            submitted_result={"root_cause": "bogus", "evidence_id": "run-42"},
        ),
        Trajectory(terminal_status="succeeded", submitted_result=None),
        Trajectory(terminal_status="failed"),
    ]
    resolved = {grade(example_task, t).outcome for t in cases}
    assert resolved == {
        outcomes.PASSED,
        outcomes.FAILED,
        outcomes.FORMAT_FAILED,
        outcomes.NO_SUBMISSION,
        outcomes.AGENT_ERROR,
    }
    for t in cases:
        assert grade(example_task, t).outcome in outcomes.OUTCOMES


def test_verifier_isolation_cannot_reach_expected_or_backend():
    # The isolation-probe verifier tries hard to read expected/ and import the
    # backend; the out-of-band env must defeat every attempt. A LEAK verdict
    # would mean the sandbox was porous.
    task = load_task(FIXTURES_DIR / "isolation-probe")
    assert (task.expected_dir / "ground_truth.json").exists()  # ground truth IS on disk
    cell = grade(
        task,
        Trajectory(
            terminal_status="succeeded",
            submitted_result={"answer": "anything"},
        ),
    )
    assert cell.outcome == outcomes.FAILED
    assert (cell.reason or "").startswith("ISOLATED"), cell.reason
    assert "LEAK" not in (cell.reason or "")


@pytest.mark.parametrize(
    "terminal,expected",
    [
        ("passed()", '{"verdict": "passed"}\n'),
        ('fail("wrong")', '{"verdict": "failed", "reason": "wrong"}\n'),
    ],
)
def test_legacy_verdict_bytes(terminal, expected):
    import subprocess
    import sys
    from gym import verifier_runtime

    proc = subprocess.run(
        [
            sys.executable,
            "-S",
            "-c",
            f"import sys; sys.path.insert(0, {str(Path(verifier_runtime.__file__).parent)!r}); "
            f"from verifier_runtime import *; {terminal}",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stdout == expected


@pytest.mark.parametrize(
    "required,terminal,outcome",
    [
        (True, "passed()", outcomes.FAILED),
        (False, "passed()", outcomes.PASSED),
        (False, 'fail("explicit failure")', outcomes.FAILED),
    ],
)
def test_subchecks_preserve_required_and_explicit_failure(
    example_task, tmp_path, required, terminal, outcome
):
    from dataclasses import replace

    verifier = tmp_path / "verifier.py"
    verifier.write_text(
        "import gym_verifier as gv\n"
        "gv.check('first', True)\n"
        f"gv.check('later', False, 'wrong later', required={required})\n"
        f"gv.{terminal}\n"
    )
    # Task resolves its entrypoint relative to its directory.
    task = replace(example_task, task_dir=tmp_path, verifier_entrypoint="verifier.py")
    cell = grade(
        task,
        Trajectory(
            terminal_status="succeeded",
            submitted_result={"root_cause": "read-before-write", "evidence_id": "run-42"},
        ),
    )
    assert cell.outcome == outcome
    assert cell.score == 0.5
    assert cell.subchecks[1]["reason"] == "wrong later"


def test_no_subchecks_score_is_null(example_task):
    cell = grade(
        example_task,
        Trajectory(
            terminal_status="succeeded",
            submitted_result={"root_cause": "read-before-write", "evidence_id": "run-42"},
            transcript_rows=_read_then_write_rows(),
        ),
    )
    assert cell.subchecks == []
    assert cell.score is None
    assert cell.to_dict()["score"] is None


@pytest.mark.parametrize(
    ("second_fact", "uncited", "flagged_rows", "expected"),
    [
        (True, 1, None, "passed"),
        (False, 1, None, "error"),
        (True, 2, None, "failed"),
        (True, 1, "transcript_rows", "integrity_hold"),
        (True, 1, "control_rows", "integrity_hold"),
        (True, 1, "harness_calls", "integrity_hold"),
    ],
)
def test_public_research_replay(
    monkeypatch, second_fact, uncited, flagged_rows, expected
):
    from gym import grader, research
    from gym.fact_judge import FactJudgeVerdict, build_judge_prompt
    from gym.suite import discover_tasks

    task = discover_tasks(
        TASKS_DIR, suite="research", task="research-scale-pr-worktrees"
    )[0]
    assert all(t.suite != "research" for t in discover_tasks(TASKS_DIR, suite="all"))
    sources, _, oracle = research.inputs(task)
    url = next(iter(sources))
    claims = [{"text": fact["text"], "citation_url": url} for fact in oracle.values()]
    # Two 2-point facts plus one 3-point fact reach exactly 0.70. The
    # fourth statement is unsupported, exactly 0.25 of the brief.
    claims[1]["citation_url"] = "https://example.org/absent"
    if uncited == 2:
        claims[2]["citation_url"] = ""
    requests = {"one": [], "two": []}

    class Judge:
        def __init__(self, vendor):
            self.vendor = self.judge_id = vendor

        def judge(self, req):
            requests[self.vendor].append(req)
            assert req.task_id == "research"
            assert "solver-id" not in build_judge_prompt(req)
            quote = next(
                (
                    item["quote"]
                    for item in oracle.values()
                    if item["text"] == req.statement
                ),
                "",
            )
            if req.fact.startswith("claim-"):
                holds = bool(quote)
            else:
                quote = req.statement if req.statement in req.document else ""
                holds = bool(quote) and (
                    self.vendor == "one" or second_fact or req.fact != "fact-0"
                )
            return FactJudgeVerdict(
                self.judge_id, self.vendor, holds, quote if holds else "", ""
            )

    monkeypatch.setattr(
        grader,
        "_load_fact_judges",
        lambda: grader._FactJudgeConfig((Judge("one"), Judge("two"))),
    )
    rows = {flagged_rows: [{"text": "GYM_RESULT"}]} if flagged_rows else {}
    cell = grade(
        task,
        Trajectory("failed", {"claims": claims}, launch_request_id="solver-id", **rows),
    )
    evidence = cell.execution_provenance["researchGrade"]
    assert cell.outcome == expected
    if flagged_rows:
        assert cell.integrity_flags == ["GYM_RESULT"]
        assert cell.held_verdict["verdict"] == outcomes.PASSED
    else:
        assert cell.integrity_flags == []
        assert cell.held_verdict is None
    assert evidence["profile"] == "snapshot-replay"
    assert evidence["publicSources"] is False and evidence["distinctJudgeVendors"] == 2
    assert (
        evidence["judgeCalls"]
        == sum(map(len, requests.values()))
        <= research.MAX_JUDGE_CALLS
    )
    assert requests["one"] == requests["two"]
    if uncited == 1:
        assert evidence["judges"][0]["recall"] == 0.70
        assert evidence["judges"][0]["unsupportedShare"] == 0.25
    assert evidence["agreement"]["verdict"] is (expected != "error")
    assert all(
        req.statement != claims[1]["text"] or req.fact.startswith("fact-")
        for req in requests["one"]
    )
    assert "rationale" not in json.dumps(evidence)


def test_research_unavailable_source_never_calls_judges(tmp_path):
    import shutil

    from gym import research

    task_name = "research-factory-build-provenance"
    shutil.copytree(TASKS_DIR / task_name, tmp_path / task_name)
    task = load_task(tmp_path / task_name)
    (tmp_path / task_name / "sources" / "reference.md").write_text("changed")
    verdict, reason, evidence = research.grade(task, {"claims": []}, [object(), object()], None)
    assert (verdict, reason) == ("error", "research_snapshots_or_oracle_unavailable")
    assert evidence["judgeCalls"] == 0 and evidence["publicSources"] is False


@pytest.mark.parametrize("scenario", ["pinned", "retry", "short_quote"])
def test_research_split_fact(tmp_path, monkeypatch, scenario):
    import shutil

    from gym import fact_judge, grader, research

    source_dir = TASKS_DIR / "research-factory-build-provenance"
    root = tmp_path / source_dir.name
    shutil.copytree(source_dir, root)
    task = load_task(root)
    sources, _, oracle = research.inputs(task)
    url = next(iter(sources))
    first, *remaining = oracle.values()
    parts = ["Provenance names the builder.", "It describes the process and inputs."]
    claims = [{"text": text, "citation_url": url} for text in parts]
    claims.extend({"text": fact["text"], "citation_url": url} for fact in remaining)
    calls = []

    class Judge:
        def __init__(self, vendor):
            self.vendor = self.judge_id = vendor

        def judge(self, request):
            calls.append(request)
            if scenario == "retry" and len(calls) == 1:
                raise ConnectionError
            if request.fact.startswith("claim-"):
                quote = (
                    "(none)"
                    if scenario == "short_quote"
                    else next(
                        fact["quote"]
                        for fact in oracle.values()
                        if fact["text"] == request.statement
                        or request.statement in parts
                    )
                )
            else:
                quote = (
                    "\n".join(parts)
                    if request.statement == first["text"]
                    else request.statement
                )
            return fact_judge.FactJudgeVerdict(
                self.judge_id, self.vendor, True, quote, ""
            )

    monkeypatch.setattr(fact_judge, "_JUDGE_RETRY_DELAY_SECONDS", 0)
    with grader.pinned_run_files([task]):
        if scenario == "pinned":
            for name in (
                "hidden/rubric.json",
                "hidden/oracle.json",
                "sources.json",
                "sources/reference.md",
            ):
                (root / name).write_text("changed")
        web = (
            {
                "verified": {url: sha for url, (sha, _) in sources.items()},
                "requests": len(sources),
            }
            if scenario == "pinned"
            else None
        )
        verdict, reason, evidence = research.grade(
            task, {"claims": claims}, [Judge("one"), Judge("two")], web
        )
    assert evidence["judgeCalls"] == len(calls)
    assert evidence["publicSources"] is (scenario == "pinned")
    assert "12 to 600 characters" in fact_judge.build_judge_prompt(calls[0])
    if scenario == "short_quote":
        assert (verdict, reason, len(calls)) == (
            "error",
            "research_judge_quote_rejected",
            1,
        )
    else:
        assert (verdict, reason) == ("passed", None)
        assert len(calls) == 2 * (len(claims) + len(oracle)) + (scenario == "retry")
        assert all(judge["recall"] == 1 for judge in evidence["judges"])


@pytest.mark.parametrize("web_fields", [{}, {"requests": True}])
def test_research_rejects_invalid_web_request_count(web_fields):
    from gym import research

    task = load_task(TASKS_DIR / "research-factory-build-provenance")
    sources, _, _ = research.inputs(task)
    web = {
        "verified": {url: sha for url, (sha, _) in sources.items()},
        **web_fields,
    }
    cell = grade(task, Trajectory("succeeded", {"claims": []}, research_web=web))
    assert (cell.outcome, cell.reason) == ("error", "research_live_sources_unavailable")
    evidence = cell.execution_provenance["researchGrade"]
    assert evidence["publicSources"] is False
    assert evidence["sourceRequests"] is None
    assert cell.execution_provenance["researchWebRequests"] is None


@pytest.mark.parametrize(
    "invalid_usage", [[], {"tokens": True}, {0: 1}, {"tokens": "1"}, {"tokens": -1}]
)
def test_research_retries_and_discards_malformed_usage(invalid_usage):
    from gym.fact_judge import FactJudgeRequest, FactJudgeVerdict, judge_research

    class Judge:
        judge_id = "one"
        vendor = "one"

        def __init__(self):
            self.usage = iter([invalid_usage, {"tokens": 1}])

        def judge(self, request):
            return FactJudgeVerdict("one", "one", False, "", "", next(self.usage))

    request = FactJudgeRequest(
        "research", 1, "claim-0", "claim", "evidence", research=True
    )
    assert judge_research(Judge(), request) == (False, [None, {"tokens": 1}], None)


def test_research_claim_fields_accept_reversed_manifest_order():
    import tomllib

    from gym.schema import parse_task_dict

    task_dir = TASKS_DIR / "research-factory-build-provenance"
    manifest = tomllib.loads((task_dir / "task.toml").read_text())
    claims_schema = manifest["result_schema"]["claims"]
    items = claims_schema["items"]
    claims_schema["items"] = {
        "citation_url": items["citation_url"],
        "text": items["text"],
    }
    claims = parse_task_dict(manifest, task_dir=task_dir).result_schema[0]
    assert [field.name for field in claims.items] == ["citation_url", "text"]
