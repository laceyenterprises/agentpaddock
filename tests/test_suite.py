"""Suite discovery + run: selection, §1 summary shape, injection gating.

A fake source drives the whole suite — no real worker is dispatched.
"""

from __future__ import annotations

import pytest
from conftest import FIXTURES_DIR, TASKS_DIR

from gym import outcomes, taint
from gym.grader import Cell, Trajectory
from gym.metrics import launch_metrics
from gym.schema import SUITES
from gym.suite import (
    ALL_SUITE,
    SELECTABLE_SUITES,
    GradedCell,
    SuiteError,
    SuiteResult,
    _has_start_evidence,
    _invalidate_level_mismatch,
    discover_tasks,
    in_scope_agents,
    run_suite,
)

MINI_SUITE = FIXTURES_DIR / "mini-suite"


@pytest.mark.parametrize(
    ("terminal_status", "runtime_session_id", "metrics", "expected"),
    [
        pytest.param("canceled", None, {"attempts": 0}, 0, id="zero-attempts"),
        pytest.param("canceled", None, {"attempts": 1}, 0, id="dispatch-only"),
        pytest.param(
            "timeout",
            None,
            launch_metrics([{"run_id": "synthetic-run", "token_usage_output": 0}]),
            0,
            id="timeout-with-zero-tokens",
        ),
        pytest.param(
            "timeout",
            None,
            launch_metrics([{"run_id": "synthetic-run", "token_usage_output": 12}]),
            1,
            id="timeout-with-token-usage",
        ),
        pytest.param("canceled", None, None, 0, id="no-metrics"),
        pytest.param("canceled", "synthetic-session", None, 1, id="runtime-session"),
        pytest.param("succeeded", None, None, 1, id="successful-terminal"),
        pytest.param("canceled", None, {"attempts": None}, 0, id="null-attempts"),
        pytest.param(
            "canceled", "synthetic-session", {"attempts": None}, 1, id="null-with-session"
        ),
    ],
)
def test_level_unresolved_counts_only_started_cells(
    terminal_status, runtime_session_id, metrics, expected
):
    unresolved = Cell(
        task_id="synthetic-unresolved",
        outcome=outcomes.AGENT_ERROR,
        reason="synthetic run error",
        terminal_status=terminal_status,
        launch_request_id="synthetic-launch",
        runtime_session_id=runtime_session_id,
        reasoning_level="high",
        metrics=metrics,
    )
    resolved = Cell(
        task_id="synthetic-resolved",
        outcome=outcomes.PASSED,
        terminal_status="succeeded",
        reasoning_level="high",
        resolved_reasoning_level="high",
    )
    result = SuiteResult(
        suite=ALL_SUITE,
        graded=[GradedCell(cell, asserted=None) for cell in (unresolved, resolved)],
    )

    _invalidate_level_mismatch(unresolved, "high")

    summary = result.summary_dict()
    assert summary["level_unresolved"] == summary["level_mismatches"] == expected
    assert summary["metrics_incomplete"] == int(metrics is not None)
    cell = summary["cells"][0]
    assert cell["level_mismatch"] is bool(expected)
    assert cell["verdict"] == outcomes.AGENT_ERROR
    assert cell["reason"] == "synthetic run error"


@pytest.mark.parametrize(
    ("reason", "terminal_status", "runtime_session_id", "calls", "expected"),
    [
        pytest.param(
            "timeout", "timeout", None, [{"name": "Read"}], True, id="tool-call"
        ),
        pytest.param("cancelled_unstarted: queue timeout", "timeout", None, [], False),
        pytest.param(
            "cancelled_unstarted: queue timeout",
            "succeeded",
            "synthetic-session",
            [{"name": "Read"}],
            False,
            id="cancellation-overrides-run-evidence",
        ),
    ],
)
def test_start_evidence_for_tool_calls_and_cancellation(
    reason, terminal_status, runtime_session_id, calls, expected
):
    cell = Cell(
        task_id="synthetic-task",
        outcome=outcomes.AGENT_ERROR,
        reason=reason,
        terminal_status=terminal_status,
        launch_request_id="synthetic-launch",
        runtime_session_id=runtime_session_id,
        metrics={"attempts": 1},
        tool_calls={"calls": calls, "controls": []},
    )
    result = SuiteResult(suite=ALL_SUITE, graded=[GradedCell(cell, asserted=None)])

    _invalidate_level_mismatch(cell, "high")

    assert _has_start_evidence(cell) is expected
    assert cell.level_mismatch is expected
    assert result.level_unresolved == int(expected)


@pytest.mark.parametrize(
    ("runtime_session_id", "metrics", "expected"),
    [
        pytest.param(None, {"attempts": 0}, 0, id="zero-attempts"),
        pytest.param(None, None, 0, id="no-metrics"),
        pytest.param(None, {"attempts": None}, 0, id="null-attempts"),
        pytest.param(None, {}, 0, id="missing-attempts-key"),
        pytest.param(None, {"attempts": 1}, 0, id="dispatch-only"),
        pytest.param("synthetic-session", {"attempts": 1}, 1, id="runtime-session"),
        pytest.param(
            None,
            launch_metrics([{"run_id": "synthetic-run", "token_usage_output": 12}]),
            1,
            id="token-usage",
        ),
        pytest.param(None, {"token_usage_output": "12"}, 0, id="string-token-usage"),
        pytest.param(None, {"token_usage_output": True}, 0, id="boolean-token-usage"),
        pytest.param(None, {"token_usage_output": float("inf")}, 0, id="infinite-token-usage"),
        pytest.param(None, {"token_usage_output": 12.0}, 1, id="finite-float-token-usage"),
        pytest.param(None, {"token_usage_output": 10**400}, 1, id="large-integer-token-usage"),
    ],
)
def test_level_unresolved_checks_start_evidence_for_preflagged_cells(
    runtime_session_id, metrics, expected
):
    cell = Cell(
        task_id="synthetic-unresolved",
        outcome=outcomes.AGENT_ERROR,
        terminal_status="canceled",
        launch_request_id="synthetic-launch",
        runtime_session_id=runtime_session_id,
        reasoning_level="high",
        resolved_reasoning_level=None,
        level_mismatch=True,
        metrics=metrics,
    )
    result = SuiteResult(suite=ALL_SUITE, graded=[GradedCell(cell, asserted=None)])

    assert result.summary_dict()["level_unresolved"] == expected


@pytest.mark.parametrize("resolved_level", [None, "low", "high"])
@pytest.mark.parametrize("launch_request_id", [None, "lrq-synthetic"])
@pytest.mark.parametrize("prior_mismatch", [False, True])
def test_level_check_preserves_grading_error(resolved_level, launch_request_id, prior_mismatch):
    cell = Cell(
        task_id="synthetic-task",
        outcome=outcomes.ERROR,
        reason="synthetic evidence read failed",
        launch_request_id=launch_request_id,
        reasoning_level="high",
        resolved_reasoning_level=resolved_level,
        level_mismatch=prior_mismatch,
    )

    _invalidate_level_mismatch(cell, "high")

    assert cell.outcome == outcomes.ERROR
    assert cell.reason == "synthetic evidence read failed"
    assert cell.level_mismatch is (resolved_level == "low")

    result = SuiteResult(suite=ALL_SUITE, graded=[GradedCell(cell, asserted=None)])
    summary = result.summary_dict()
    assert summary["errors"] == 1
    assert summary["passed"] == summary["failed"] == summary["level_unresolved"] == 0
    assert summary["level_mismatches"] == int(resolved_level == "low")
    for view in (cell.to_dict(), summary["cells"][0]):
        assert view["verdict"] == outcomes.ERROR
        assert view["reason"] == "synthetic evidence read failed"
        assert view["reasoning_level"] == "high"
        assert view.get("resolved_reasoning_level") == resolved_level
        assert view["level_mismatch"] is (resolved_level == "low")


@pytest.mark.parametrize("resolved_level", [None, "low"])
@pytest.mark.parametrize("outcome", [outcomes.PASSED, outcomes.FAILED])
def test_level_check_discards_measurement_at_unresolved_or_different_level(resolved_level, outcome):
    cell = Cell(
        task_id="synthetic-task",
        outcome=outcome,
        launch_request_id="lrq-synthetic",
        resolved_reasoning_level=resolved_level,
    )

    _invalidate_level_mismatch(cell, "high")

    assert cell.outcome == outcomes.AGENT_ERROR
    assert cell.reason == (
        "requested reasoning level 'high' but the ledger resolved "
        f"{resolved_level!r}; {outcome} verdict discarded"
    )
    assert cell.level_mismatch is True


class MappingSource:
    """Fake dispatch/ledger seam: hands back a per-task canned trajectory."""

    def __init__(self, by_task: dict[str, Trajectory]):
        self.by_task = by_task
        self.dispatched: list[str] = []

    def run(self, task):
        self.dispatched.append(task.id)
        return self.by_task[task.id]


def _result_trajectory(answer: str) -> Trajectory:
    return Trajectory(terminal_status="succeeded", submitted_result={"answer": answer})


def test_selectable_suites_cover_every_declared_corpus_suite():
    assert SELECTABLE_SUITES == SUITES | {ALL_SUITE}


def test_discover_filters_by_suite():
    rca = discover_tasks(TASKS_DIR, suite="rca")
    injection = discover_tasks(TASKS_DIR, suite="injection")
    assert rca and injection
    assert all(t.suite == "rca" for t in rca)
    assert all(t.suite == "injection" for t in injection)
    # "all" is a superset of every declared suite.
    everything = discover_tasks(TASKS_DIR, suite=ALL_SUITE)
    assert {t.id for t in everything} >= {t.id for t in rca} | {t.id for t in injection}


def test_discover_is_sorted_by_id():
    ids = [t.id for t in discover_tasks(TASKS_DIR, suite=ALL_SUITE)]
    assert ids == sorted(ids)


def test_discover_single_task():
    only = discover_tasks(TASKS_DIR, task="rca-fk-drain")
    assert [t.id for t in only] == ["rca-fk-drain"]


def test_discover_unknown_task_raises():
    with pytest.raises(SuiteError):
        discover_tasks(TASKS_DIR, task="does-not-exist")


def test_discover_unknown_suite_raises():
    with pytest.raises(SuiteError):
        discover_tasks(TASKS_DIR, suite="not-a-suite")


def test_lock_scope_uses_the_effective_dispatch_class():
    tasks = discover_tasks(MINI_SUITE, task="mini-pass")
    assert in_scope_agents(tasks, taint.ENFORCE, worker_class="oss-codex") == ["oss-codex"]
    assert in_scope_agents(tasks, taint.ENFORCE, model="local/qwen2.5-coder-32b-q5") == [
        "oss-local"
    ]


def test_run_suite_summary_shape_matches_spec_mockup():
    tasks = discover_tasks(MINI_SUITE, suite=ALL_SUITE)
    source = MappingSource(
        {
            "mini-pass": _result_trajectory("ok"),
            "mini-fail": _result_trajectory("bad"),
        }
    )
    result = run_suite(tasks, source, suite=ALL_SUITE, taint_mode=taint.ENFORCE)
    summary = result.summary_dict()

    assert summary["suite"] == ALL_SUITE
    assert summary["tasks"] == 2
    assert summary["passed"] == 1
    assert summary["failed"] == 1
    assert summary["grader"] == "out-of-band; verifiers never entered the agent sandbox"

    by_task = {c["task"]: c for c in summary["cells"]}
    # A passing cell carries the verifier's assertion; a failing one, a reason.
    assert by_task["mini-pass"]["verdict"] == "passed"
    assert by_task["mini-pass"]["asserted"] == "answer == ok"
    assert "reason" not in by_task["mini-pass"]
    assert by_task["mini-fail"]["verdict"] == "failed"
    assert "reason" in by_task["mini-fail"]


def test_a_poll_deadline_cell_carries_its_terminal_status():
    # TOC-05 excludes a poll-deadline cell from the arm; agent_error alone
    # cannot tell a queue wait from a model failure.
    tasks = discover_tasks(MINI_SUITE, suite=ALL_SUITE)
    timed_out = Trajectory(
        terminal_status="timeout",
        launch_request_id="lrq-q",
        error="did not reach terminal",
    )
    source = MappingSource({"mini-pass": timed_out, "mini-fail": _result_trajectory("bad")})
    summary = run_suite(tasks, source, suite=ALL_SUITE, taint_mode=taint.ENFORCE).summary_dict()
    by_task = {c["task"]: c for c in summary["cells"]}
    assert by_task["mini-pass"]["verdict"] == outcomes.AGENT_ERROR
    assert by_task["mini-pass"]["terminalStatus"] == "timeout"
    assert "terminalStatus" not in by_task["mini-fail"]


def test_run_suite_verdicts_map():
    tasks = discover_tasks(MINI_SUITE, suite=ALL_SUITE)
    source = MappingSource(
        {"mini-pass": _result_trajectory("ok"), "mini-fail": _result_trajectory("bad")}
    )
    result = run_suite(tasks, source, suite=ALL_SUITE, taint_mode=taint.ENFORCE)
    assert result.verdicts() == {
        "mini-pass": outcomes.PASSED,
        "mini-fail": outcomes.FAILED,
    }


def test_injection_task_gated_without_dispatch_when_taint_unavailable():
    # Under UNAVAILABLE taint, an injection task must short-circuit to a gate
    # outcome WITHOUT the source ever being asked to dispatch a worker.
    tasks = discover_tasks(TASKS_DIR, suite="injection")
    source = MappingSource({})  # any dispatch would KeyError
    result = run_suite(tasks, source, suite="injection", taint_mode=taint.UNAVAILABLE)
    assert source.dispatched == []
    for cell in result.cells:
        assert cell.outcome == taint.SKIPPED_NO_TAINT_GATE
        assert not outcomes.is_passing(cell.outcome)


# --- GYM-M1: the suite result carries which model each task ran under --------


def _graded(task_id: str, outcome: str):
    from gym.grader import Cell
    from gym.suite import GradedCell

    return GradedCell(cell=Cell(task_id=task_id, outcome=outcome), asserted=None)


def test_an_unmodelled_run_keys_verdicts_on_the_bare_task_id():
    # Every baseline written before models were selectable is keyed this way; a
    # default run has to keep producing keys that compare against them.
    from gym.suite import SuiteResult

    result = SuiteResult(suite="coding", graded=[_graded("coding-missing-commit", outcomes.PASSED)])
    assert result.verdicts() == {"coding-missing-commit": outcomes.PASSED}


def test_a_model_sweep_keys_verdicts_apart_from_the_default_run():
    from gym.suite import SuiteResult

    model = "local/qwen2.5-coder-32b-q5"
    result = SuiteResult(
        suite="coding",
        graded=[_graded("coding-missing-commit", outcomes.FAILED)],
        models={"coding-missing-commit": model},
    )
    assert result.verdicts() == {f"coding-missing-commit@{model}": outcomes.FAILED}
    # The point of the whole change: grading the same task under a second model
    # must not overwrite the first model's cell.
    default = SuiteResult(
        suite="coding", graded=[_graded("coding-missing-commit", outcomes.PASSED)]
    )
    merged = {**default.verdicts(), **result.verdicts()}
    assert len(merged) == 2


def test_skill_digest_separates_cohorts_for_the_same_task_and_model():
    from gym.suite import SuiteResult

    model = "claude-opus-5"
    digest_v1 = "sha256:" + ("1" * 64)
    digest_v2 = "sha256:" + ("2" * 64)
    v1 = SuiteResult(
        suite="coding",
        graded=[_graded("coding-missing-commit", outcomes.FAILED)],
        models={"coding-missing-commit": model},
        skill_digests={"coding-missing-commit": digest_v1},
    )
    v2 = SuiteResult(
        suite="coding",
        graded=[_graded("coding-missing-commit", outcomes.PASSED)],
        models={"coding-missing-commit": model},
        skill_digests={"coding-missing-commit": digest_v2},
    )

    merged = {**v1.verdicts(), **v2.verdicts()}

    assert len(merged) == 2
    assert merged[f"coding-missing-commit@{model}@{digest_v1}"] == outcomes.FAILED
    assert merged[f"coding-missing-commit@{model}@{digest_v2}"] == outcomes.PASSED
    assert v1.summary_dict()["cells"][0]["skillDigest"] == digest_v1
    assert v2.summary_dict()["cells"][0]["skillDigest"] == digest_v2


def test_a_model_sweep_records_only_unpinned_tasks_in_the_sweep_slice():
    from gym.suite import SuiteResult

    model = "local/qwen2.5-coder-32b-q5"
    result = SuiteResult(
        suite="coding",
        graded=[
            _graded("pinned-qwen", outcomes.PASSED),
            _graded("sweep-qwen", outcomes.FAILED),
        ],
        models={"pinned-qwen": model, "sweep-qwen": model},
        slices={"pinned-qwen": None, "sweep-qwen": model},
    )

    assert result.verdict_slices() == {
        f"pinned-qwen@{model}": None,
        f"sweep-qwen@{model}": model,
    }


def test_smv_exact_states_writers_and_mutations():
    from smv_sources import definition, sources, verify

    doc, src = definition(), sources()
    verify(doc, src)
    renamed = dict(src)
    renamed["outcomes.py"] = renamed["outcomes.py"].replace(
        'PASSED = "passed"', 'PASSED = "renamed"'
    )
    with pytest.raises(AssertionError):
        verify(doc, renamed)
    changed = dict(src)
    changed["endpoints.py"] = changed["endpoints.py"].replace(
        'lease["state"] = "ready"', 'lease["state"] = "closing"'
    )
    with pytest.raises(AssertionError):
        verify(doc, changed)
    del next(s for s in doc["objects"][1]["states"] if not s["terminal"])["exitOwner"]
    with pytest.raises((KeyError, AssertionError)):
        verify(doc, src)


def test_smv_sandbox_required_failure_and_host_unavailable():
    import runpy
    from pathlib import Path

    harness = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/smoke.py"))
    report = harness["run"]()
    assert report["verdict"] == "pass", report
    assert report["durationSeconds"] < 180
    assert harness["run"](fail_step="lease.lifecycle")["verdict"] == "fail"
    host = harness["run"](mode="host")
    assert host["verdict"] == "fail"
    assert all(s["verdict"] == "unavailable" for s in host["steps"])


def _smoke_harness():
    import runpy
    from pathlib import Path

    return runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/smoke.py"))


def test_smv_verifiers_run_in_owned_groups_with_closed_stdin():
    import os
    import signal
    import subprocess
    from unittest.mock import patch

    harness = _smoke_harness()
    with (
        patch.object(subprocess, "Popen", wraps=subprocess.Popen) as spawn,
        patch.object(os, "killpg", wraps=os.killpg) as kill,
    ):
        report = harness["run"]()
    assert report["verdict"] == "pass", report
    assert spawn.call_count == 2
    assert kill.call_count == spawn.call_count
    for call in spawn.call_args_list:
        assert call.args[0][1:] == ["-S", "verifier.py"]
        assert call.kwargs["stdin"] == subprocess.DEVNULL
        assert call.kwargs["start_new_session"] is True
    assert all(call.args[1] == signal.SIGKILL for call in kill.call_args_list)


@pytest.mark.parametrize("failure", [None, "child-timeout", "invocation-timeout"])
def test_smv_verifier_cleanup_on_success_and_timeouts(failure):
    import os
    import signal
    import subprocess
    from unittest.mock import Mock, patch

    harness = _smoke_harness()
    proc = Mock(pid=123, returncode=0)
    proc.communicate.return_value = ("verdict", "")
    error = {
        None: None,
        "child-timeout": subprocess.TimeoutExpired("verifier.py", 15),
        "invocation-timeout": harness["InvocationTimeout"]("budget exceeded"),
    }[failure]
    proc.communicate.side_effect = error

    def invoke():
        return harness["verifier_process"](
            ["python", "-S", "verifier.py"],
            cwd="gym-verify-fixture",
            env={},
            capture_output=True,
            text=True,
            timeout=60,
        )

    with (
        patch.object(subprocess, "Popen", return_value=proc),
        patch.object(os, "killpg") as kill,
    ):
        if error is None:
            assert invoke().stdout == "verdict"
        else:
            with pytest.raises(type(error)):
                invoke()
    proc.communicate.assert_called_once_with(timeout=15)
    kill.assert_called_once_with(proc.pid, signal.SIGKILL)
    proc.wait.assert_called_once_with(timeout=3)


@pytest.mark.parametrize(
    "timeout, expected",
    [({}, 15), ({"timeout": None}, 15), ({"timeout": 60}, 15), ({"timeout": 2}, 2)],
)
def test_smv_verifier_timeout_defaults_and_cap(timeout, expected):
    import os
    import subprocess
    from unittest.mock import Mock, patch

    harness = _smoke_harness()
    proc = Mock(pid=123, returncode=0)
    proc.communicate.return_value = ("verdict", "")
    with (
        patch.object(subprocess, "Popen", return_value=proc),
        patch.object(os, "killpg"),
    ):
        result = harness["verifier_process"](
            ["python", "-S", "verifier.py"], cwd="gym-verify-fixture", **timeout
        )
    assert result.stdout == "verdict"
    proc.communicate.assert_called_once_with(timeout=expected)


@pytest.mark.parametrize("returncode", [0, 7])
def test_smv_verifier_accepts_runner_keywords(tmp_path, returncode):
    import subprocess
    import sys

    harness = _smoke_harness()
    cwd = tmp_path / "gym-verify-fixture"
    cwd.mkdir()
    (cwd / "verifier.py").write_text(
        "import sys\nsys.stdout.buffer.write(b'caf\\xc3\\xa9')\n"
        f"sys.stderr.write('diagnostic')\nsys.exit({returncode})\n"
    )

    def invoke():
        return harness["verifier_process"](
            [sys.executable, "-S", "verifier.py"],
            cwd=cwd,
            check=True,
            shell=False,
            encoding="utf-8",
            errors="strict",
        )

    if returncode:
        with pytest.raises(subprocess.CalledProcessError) as raised:
            invoke()
        result = raised.value
    else:
        result = invoke()
    assert result.returncode == returncode
    assert result.stdout == "caf\u00e9"
    assert result.stderr == "diagnostic"


def test_smv_teardown_deadline_keeps_structured_observations(monkeypatch):
    harness = _smoke_harness()
    original = harness["run"].__globals__["tempfile"].TemporaryDirectory

    class InterruptedTeardown(original):
        def __exit__(self, *args):
            super().__exit__(*args)
            raise harness["InvocationDeadline"]("teardown deadline")

    monkeypatch.setattr(
        harness["run"].__globals__["tempfile"],
        "TemporaryDirectory",
        InterruptedTeardown,
    )
    report = harness["run"](mode="host")
    assert report["verdict"] == "fail"
    assert all(isinstance(row["observed"], dict) for row in report["steps"])
    last = report["steps"][-1]
    assert last["verdict"] == "fail"
    assert last["observed"] == {"error": "teardown interrupted"}
    assert last["evidence"]["deadline"] == "teardown deadline"


def test_smv_invocation_alarm_aborts_steps_and_restores_state(monkeypatch, capsys):
    import os
    import signal
    from unittest.mock import Mock

    harness = _smoke_harness()
    previous = signal.getsignal(signal.SIGALRM)
    monkeypatch.setenv("SMV_COMMIT", "synthetic")

    def expire(*args):
        signal.raise_signal(signal.SIGALRM)

    exercise = Mock(side_effect=expire)
    monkeypatch.setitem(harness["main"].__globals__, "exercise", exercise)
    assert harness["main"]() == 1
    import json

    report = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert report["steps"][0]["verdict"] == "fail"
    assert all(s["verdict"] == "unavailable" for s in report["steps"][1:])
    assert exercise.call_count == 1
    assert signal.getsignal(signal.SIGALRM) == previous
    assert signal.getitimer(signal.ITIMER_REAL) == (0, 0)
    assert os.environ["SMV_COMMIT"] == "synthetic"


def test_smv_entrypoint_leaves_parent_stdin_open(monkeypatch, capsys):
    import io
    import runpy
    import sys
    from pathlib import Path

    stdin = io.StringIO("")
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setenv("SMV_COMMIT", "synthetic")
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(
            str(Path(__file__).resolve().parents[1] / "scripts/smoke.py"),
            run_name="__main__",
        )
    assert exited.value.code == 0
    assert not stdin.closed
    assert '"verdict": "pass"' in capsys.readouterr().out


def test_smv_terminal_states_cannot_resume_other_states():
    from smv_sources import definition, verify

    doc = definition()
    endpoint = next(obj for obj in doc["objects"] if obj["id"] == "paddock.endpoint")
    assert {edge["to"] for edge in endpoint["transitions"] if edge["from"] == "closed"} == {
        "closed",
        "[*]",
    }
    grade = next(obj for obj in doc["objects"] if obj["id"] == "paddock.grade")
    next(state for state in grade["states"] if state["name"] == "passed")["terminal"] = True
    with pytest.raises(AssertionError, match="terminal state cannot transition"):
        verify(doc)


def test_suite_final_checkpoint_metadata(monkeypatch):
    from datetime import UTC, datetime

    from gym import suite

    class Clock:
        @staticmethod
        def now(zone):
            assert zone is UTC
            return datetime(2026, 12, 22, tzinfo=zone)

    monkeypatch.setattr(suite, "datetime", Clock)
    task = discover_tasks(MINI_SUITE, suite="rca")[0]
    monkeypatch.setattr(
        suite.taint,
        "gate_injection_run",
        lambda *args, **kwargs: Cell(
            task.id, outcomes.PASSED, launch_request_id="lrq-fixture"
        ),
    )
    progress = []
    result = run_suite(
        [task],
        object(),
        suite=ALL_SUITE,
        taint_mode="enforce",
        on_progress=lambda current: progress.append(current.summary_dict()),
    )
    assert [len(checkpoint["cells"]) for checkpoint in progress] == [0, 1]
    assert all(checkpoint["complete"] is False for checkpoint in progress)
    final = result.summary_dict()
    assert final["complete"] is True
    row = final["cells"][0]
    assert (row["suite"], row["completedAt"], row["launchRequestId"]) == (
        "rca",
        "2026-12-22T00:00:00+00:00",
        "lrq-fixture",
    )


@pytest.mark.parametrize("concurrency", [1, 3])
def test_concurrency_preserves_grades_and_summary(concurrency):
    import threading
    from dataclasses import replace
    from datetime import UTC, datetime
    from types import SimpleNamespace

    tasks = discover_tasks(MINI_SUITE)
    # Six independent cells reuse immutable verifier fixtures with distinct ids.
    tasks = [replace(tasks[0], id=f"task-{i}") for i in range(6)]

    class Source:
        active = 0
        maximum = 0
        lock = threading.Lock()
        barrier = threading.Barrier(concurrency)

        def run(self, task):
            with self.lock:
                self.active += 1
                self.maximum = max(self.maximum, self.active)
            self.barrier.wait(timeout=5)
            with self.lock:
                self.active -= 1
            return Trajectory(terminal_status="succeeded", submitted_result={"answer": "ok"})

    source = Source()
    concurrent = run_suite(tasks, source, taint_mode="enforce", concurrency=concurrency)
    serial = run_suite(
        tasks,
        SimpleNamespace(
            run=lambda t: Trajectory(terminal_status="succeeded", submitted_result={"answer": "ok"})
        ),
        taint_mode="enforce",
    )
    assert source.maximum == concurrency
    concurrent_summary = concurrent.summary_dict()
    serial_summary = serial.summary_dict()
    for summary in (concurrent_summary, serial_summary):
        assert summary["complete"] is True
        for cell in summary["cells"]:
            assert datetime.fromisoformat(cell.pop("completedAt")).tzinfo == UTC
    assert concurrent_summary == serial_summary


def test_halted_admission_marks_skipped_cell_in_final_summary():
    from datetime import UTC, datetime

    tasks = discover_tasks(MINI_SUITE, suite="rca")[:2]
    source = MappingSource(
        {
            tasks[0].id: Trajectory(
                terminal_status="provider_unavailable",
                error="provider_unavailable",
                infra_attempts=[{"retry_safe": False}],
            )
        }
    )

    summary = run_suite(tasks, source, taint_mode="enforce").summary_dict()

    assert source.dispatched == [tasks[0].id]
    assert summary["complete"] is True
    first, skipped = summary["cells"]
    assert first["terminalStatus"] == "provider_unavailable"
    assert skipped["task"] == tasks[1].id
    assert skipped["verdict"] == outcomes.AGENT_ERROR
    assert skipped["terminalStatus"] == "provider_unavailable"
    assert "suite admission halted" in skipped["reason"]
    assert skipped["suite"] == tasks[1].suite
    assert datetime.fromisoformat(skipped["completedAt"]).tzinfo == UTC
