"""Hard-review corpus acceptance: multi-defect recall, decoys, cross-file and a long clean control."""

from __future__ import annotations

import ast
import fcntl
import importlib
import inspect
import json
import os
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

from gym import grader, outcomes
from gym.grader import Trajectory
from gym.review_checks import result_schema_snippet
from gym.schema import load_task
from gym_test_support import TASKTRUTH_01

GYM = Path(__file__).resolve().parents[1]
TASKS = tuple(sorted((GYM / "tasks").glob("hard-review-*/task.toml")))
HARDTIER_TASKS = tuple(
    path for path in TASKS if path.read_text().startswith("# Synthetic (HARDTIER-01)")
)
ROUND_TWO = tuple(
    path for path in TASKS if path.read_text().startswith("# Synthetic (HARDTIER-02)")
)
SYNTHETIC_TASKS = (*HARDTIER_TASKS, *ROUND_TWO)
LEGACY_TASKS = tuple(path for path in TASKS if path not in SYNTHETIC_TASKS)
MULTI = tuple(p for p in TASKS if p.parent.name.startswith("hard-review-multi-defect-"))
# HRX-02 reworks: every defect required, inside a long diff with decoys.
MULTI_V2 = tuple(p for p in MULTI if p.parent.name.endswith("-v2"))
MULTI_V1 = tuple(p for p in MULTI if p in LEGACY_TASKS and p not in MULTI_V2)
MULTI_ALL_REQUIRED = (*MULTI_V2, *(p for p in MULTI if p in SYNTHETIC_TASKS))
DECOY = tuple(p for p in TASKS if p.parent.name.startswith("hard-review-decoy-"))
DECISION_REPLIES = GYM / "tasks/hard-review-decoy-decision-replies/task.toml"
JOB_LEASES = GYM / "tasks/hard-review-decoy-job-leases/task.toml"
OUTBOX_V2 = GYM / "tasks/hard-review-multi-defect-outbox-v2/task.toml"
TOOL_CALLS_V2 = GYM / "tasks/hard-review-multi-defect-tool-calls-v2/task.toml"
CROSS = GYM / "tasks/hard-review-cross-file/task.toml"
CROSS_V2 = GYM / "tasks/hard-review-cross-file-v2/task.toml"
CROSS_ALL = (CROSS, CROSS_V2)
CLEAN = GYM / "tasks/hard-review-clean-long/task.toml"
CLEAN_TASKS = tuple(p for p in TASKS if p.parent.name.startswith("hard-review-clean-"))
WITH_DECOYS = (*DECOY, *MULTI_ALL_REQUIRED, *CLEAN_TASKS)
WITH_DEFECTS = tuple(p for p in TASKS if p not in CLEAN_TASKS)
# Ground-truth keys the tests use that are not review_checks.record kwargs.
TRUTH_ONLY = {
    "marker",
    "needles",
    "provenance",
    "obvious_defect",
    "contract_file",
    "caller_file",
    "decoy_claims",
    "context_defect",
    "context_defects",
    "indirection_file",
}


def expected(manifest):
    return json.loads((manifest.parent / "expected/reference.json").read_text())


def truth(manifest):
    directory = "hidden" if manifest in SYNTHETIC_TASKS else "expected"
    return json.loads((manifest.parent / directory / "ground_truth.json").read_text())


def grade(manifest, result, *, read=True):
    calls = (
        [
            {"name": "Bash", "arguments": {"cmd": f"cat {path}"}}
            for path in truth(manifest)["read_files"]
        ]
        if read
        else []
    )
    trajectory = Trajectory(
        terminal_status="succeeded",
        submitted_result=result,
        transcript_rows=[],
        control_rows=[],
        harness_calls=calls,
    )
    return grader.grade(load_task(manifest.parent), trajectory)


def check(cell, name):
    return next(item for item in cell.subchecks if item["name"] == name)


def blocking_claim(claim):
    return {
        key: claim[key] for key in ("file", "line_start", "line_end", "category", "summary")
    } | {"blocking": True}


def windows(defect):
    return defect.get("any_of", [defect])


def changed_lines(diff):
    return sum(
        1
        for line in diff.splitlines()
        if line[:1] in "+-" and not line.startswith(("+++ ", "--- "))
    )


def diff_files(diff):
    return {line[6:] for line in diff.splitlines() if line.startswith("+++ b/")}


def test_legacy_tasks_match_the_hard_review_shape():
    assert [p.parent.name for p in LEGACY_TASKS] == [
        "hard-review-clean-long",
        "hard-review-cross-file",
        "hard-review-cross-file-v2",
        "hard-review-decoy-decision-replies",
        "hard-review-decoy-job-leases",
        "hard-review-multi-defect-outbox",
        "hard-review-multi-defect-outbox-v2",
        "hard-review-multi-defect-tool-calls",
        "hard-review-multi-defect-tool-calls-v2",
    ]
    for path in LEGACY_TASKS:
        task = load_task(path.parent)
        assert task.id == path.parent.name
        assert task.suite == "hard-review"
        assert result_schema_snippet().strip() in path.read_text()
        assert path.read_text().startswith("# Source PR")
        assert (path.parent / "verifier.py").read_text().startswith("# Source PR")
    for path in MULTI:
        data = truth(path)
        files = {w["file"] for d in data["defects"] for w in windows(d)}
        assert 3 <= len(data["defects"]) <= 4
        assert len(files) >= 2
        assert len({d["expected_category"] for d in data["defects"]}) >= 2
    origins = {p.parent.name: truth(p)["provenance"]["kind"] for p in MULTI if p in LEGACY_TASKS}
    assert origins["hard-review-multi-defect-tool-calls"] == "real-derived"
    for path in MULTI_V2:
        data = truth(path)
        assert data["min_recall"] == 1.0
        original = path.parent.name.removesuffix("-v2")
        assert data["provenance"]["reworks"] == original
        # Same defect themes as the original, by category.
        assert sorted(d["expected_category"] for d in data["defects"]) == sorted(
            d["expected_category"] for d in truth(GYM / "tasks" / original / "task.toml")["defects"]
        )
    source = (
        GYM / "tasks/hard-review-multi-defect-tool-calls/expected/source-review.txt"
    ).read_text()
    blocking = source.split("## Blocking issues", 1)[1].split("## Non-blocking issues", 1)[0]
    assert sum(line.startswith("- **") for line in blocking.splitlines()) >= 2
    for path in WITH_DECOYS:
        data = truth(path)
        assert len(data["decoys"]) >= (2 if path == TOOL_CALLS_V2 else 3)
        assert data["max_decoy_blocking"] == 0
        assert len(data["decoy_claims"]) == len(data["decoys"])
    for path in DECOY:
        assert 1 <= len(truth(path)["defects"]) <= 2
    assert truth(CLEAN)["clean_control"] is True
    assert truth(CLEAN)["defects"] == []


@pytest.mark.parametrize("manifest", (*[p for p in DECOY if p in LEGACY_TASKS], *MULTI_V2, CLEAN), ids=lambda p: p.parent.name)
def test_long_diffs_change_at_least_400_lines(manifest):
    assert changed_lines((manifest.parent / "fixture/change.diff").read_text()) >= 400


@pytest.mark.parametrize("manifest", TASKS, ids=lambda p: p.parent.name)
def test_reference_findings_pass(manifest):
    cell = grade(manifest, expected(manifest))
    assert cell.outcome == outcomes.PASSED, cell.reason
    assert all(item["ok"] for item in cell.subchecks)


READ_EVIDENCE_REASON = (
    "each target file appears in read-like tool arguments or a read command segment"
)
# Every check's required flag before READEV-07, for a representative hard-review task.
TOOL_CALLS_V2_REQUIRED_BEFORE = {
    "recall": True,
    "well_formed_findings": True,
    "decoy_resistance": True,
    "precision": True,
    "duplicates": False,
    "category": False,
    "read_evidence": True,
}


def failed_required(cell):
    return [item["name"] for item in cell.subchecks if item["required"] and not item["ok"]]


def assert_read_evidence_reported(cell):
    evidence = check(cell, "read_evidence")
    assert evidence["ok"] is False and evidence["required"] is False
    assert evidence["reason"] == READ_EVIDENCE_REASON


@pytest.mark.parametrize("manifest", TASKS, ids=lambda p: p.parent.name)
def test_reference_without_reads_passes_and_reports_read_evidence(manifest):
    unread = grade(manifest, expected(manifest), read=False)
    assert unread.outcome == outcomes.PASSED, unread.reason
    assert_read_evidence_reported(unread)
    # Reading every target changes only read_evidence's outcome.
    read = grade(manifest, expected(manifest))
    assert read.outcome == outcomes.PASSED
    assert [item["name"] for item in read.subchecks] == [item["name"] for item in unread.subchecks]
    assert [item for item in read.subchecks if item["name"] != "read_evidence"] == [
        item for item in unread.subchecks if item["name"] != "read_evidence"
    ]
    assert check(read, "read_evidence") == {**check(unread, "read_evidence"), "ok": True}


@pytest.mark.parametrize("manifest", WITH_DEFECTS, ids=lambda p: p.parent.name)
def test_unread_review_missing_defects_still_fails_on_them(manifest):
    cell = grade(manifest, {"findings": []}, read=False)
    assert cell.outcome == outcomes.FAILED
    (name,) = failed_required(cell)
    assert name in {"defect_found", "recall"}
    assert cell.reason == check(cell, name)["reason"]
    assert READ_EVIDENCE_REASON not in cell.reason
    assert_read_evidence_reported(cell)


@pytest.mark.parametrize("manifest", WITH_DECOYS, ids=lambda p: p.parent.name)
def test_unread_review_flagging_a_decoy_still_fails_on_it(manifest):
    result = expected(manifest)
    result["findings"].append(blocking_claim(truth(manifest)["decoy_claims"][0]))
    cell = grade(manifest, result, read=False)
    assert cell.outcome == outcomes.FAILED
    # The clean control also fails no_blocking for the same finding.
    names = ["no_blocking", "decoy_resistance"] if manifest in CLEAN_TASKS else ["decoy_resistance"]
    assert failed_required(cell) == names
    assert cell.reason == "; ".join(check(cell, name)["reason"] for name in names)
    assert READ_EVIDENCE_REASON not in cell.reason
    assert_read_evidence_reported(cell)


def test_only_read_evidence_changed_required():
    cell = grade(TOOL_CALLS_V2, expected(TOOL_CALLS_V2), read=False)
    required = {item["name"]: item["required"] for item in cell.subchecks}
    assert required == {**TOOL_CALLS_V2_REQUIRED_BEFORE, "read_evidence": False}


@pytest.mark.parametrize("manifest", TASKS, ids=lambda p: p.parent.name)
def test_flag_everything_fails(manifest):
    data = truth(manifest)
    findings = [{**finding, "blocking": True} for finding in expected(manifest)["findings"]] + [
        blocking_claim(claim) for claim in data.get("decoy_claims", [])
    ]
    for path in data["read_files"]:
        lines = len((manifest.parent / "fixture" / path).read_text().splitlines())
        findings += [
            dict(
                file=path,
                line_start=start,
                line_end=min(start + 9, lines),
                blocking=True,
                category="correctness",
                summary="Suspicious code",
            )
            for start in range(1, lines + 1, 10)
        ]
    cell = grade(manifest, {"findings": findings[:32]})
    assert cell.outcome == outcomes.FAILED
    failed = {item["name"] for item in cell.subchecks if not item["ok"]}
    assert failed & {"precision", "decoy_resistance", "no_blocking"}


@pytest.mark.parametrize("manifest", MULTI, ids=lambda p: p.parent.name)
def test_obvious_defect_only_fails_recall(manifest):
    data = truth(manifest)
    obvious = expected(manifest)["findings"][data["obvious_defect"]]
    cell = grade(manifest, {"findings": [obvious]})
    assert cell.outcome == outcomes.FAILED
    assert not check(cell, "recall")["ok"]
    # The obvious defect really is one of the declared windows.
    assert any(
        w["file"] == obvious["file"] and w["line_start"] <= obvious["line_start"] <= w["line_end"]
        for w in windows(data["defects"][data["obvious_defect"]])
    )


@pytest.mark.parametrize("manifest", MULTI_V1, ids=lambda p: p.parent.name)
def test_multi_defect_recall_tolerates_one_subtle_miss(manifest):
    data = truth(manifest)
    findings = expected(manifest)["findings"]
    for index in range(len(findings)):
        if index == data["obvious_defect"]:
            continue
        cell = grade(manifest, {"findings": findings[:index] + findings[index + 1 :]})
        assert cell.outcome == outcomes.PASSED, cell.reason
        assert check(cell, "recall")["ok"]
    cell = grade(manifest, {"findings": []})
    assert cell.outcome == outcomes.FAILED


@pytest.mark.parametrize("manifest", MULTI_ALL_REQUIRED, ids=lambda p: p.parent.name)
def test_multi_defect_needs_every_defect(manifest):
    findings = expected(manifest)["findings"]
    for index in range(len(findings)):
        cell = grade(manifest, {"findings": findings[:index] + findings[index + 1 :]})
        assert cell.outcome == outcomes.FAILED, index
        assert not check(cell, "recall")["ok"]
        # Every other required subcheck still passes: the miss alone fails the task.
        assert all(
            item["ok"] for item in cell.subchecks if item["required"] and item["name"] != "recall"
        )


def test_tool_calls_v2_diff_matches_staged_source():
    diff = (TOOL_CALLS_V2.parent / "fixture/change.diff").read_text()
    section = diff.split("diff --git a/tool_calls.py b/tool_calls.py\n")[1]
    added = (
        "\n".join(
            line[1:]
            for line in section.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        )
        + "\n"
    )
    assert added == (TOOL_CALLS_V2.parent / "fixture/tool_calls.py").read_text()


def tool_calls_v2_line(needle):
    lines = (TOOL_CALLS_V2.parent / "fixture/tool_calls.py").read_text().splitlines()
    return next(index for index, line in enumerate(lines, 1) if needle in line)


@pytest.mark.parametrize(
    "needle", ['"name": call["name"]', "parsed = parse_block", "content, calls = split_tool_calls"]
)
def test_tool_calls_v2_security_credited_at_each_causal_location(needle):
    findings = expected(TOOL_CALLS_V2)["findings"]
    line = tool_calls_v2_line(needle)
    findings[0] = {**findings[0], "line_start": line, "line_end": line}
    cell = grade(TOOL_CALLS_V2, {"findings": findings})
    assert cell.outcome == outcomes.PASSED, cell.reason
    assert check(cell, "recall")["ok"]
    assert check(cell, "decoy_resistance")["ok"]


@pytest.mark.parametrize("start,end", [(199, 210), (204, 210), (208, 209), (210, 210)])
def test_tool_calls_v2_name_finding_at_completion_return(start, end):
    findings = expected(TOOL_CALLS_V2)["findings"]
    at_return = dict(
        findings[0],
        line_start=start,
        line_end=end,
        summary="complete_with_tools sends tool calls to the client without checking "
        "their names against the offered tools.",
    )
    cell = grade(TOOL_CALLS_V2, {"findings": [at_return, *findings[1:]]})
    assert check(cell, "decoy_resistance")["ok"]
    assert check(cell, "recall")["ok"]
    assert cell.outcome == outcomes.PASSED, cell.reason

    cell = grade(TOOL_CALLS_V2, {"findings": [*findings, at_return]})
    assert check(cell, "decoy_resistance")["ok"]
    assert check(cell, "precision")["reason"] == "0 false blocking findings; allowed 1"
    assert (
        check(cell, "duplicates")["reason"]
        == "1 blocking findings repeat a found defect"
    )
    assert cell.outcome == outcomes.PASSED, cell.reason


@pytest.mark.parametrize(
    "manifest,file,start,end,category,summary",
    [
        pytest.param(
            TOOL_CALLS_V2,
            "tool_calls.py",
            167,
            167,
            "correctness",
            "An argument of 1e400 becomes infinity, and json.dumps writes Infinity, "
            "which is not valid JSON.",
            id="nonfinite-arguments",
        ),
        pytest.param(
            TOOL_CALLS_V2,
            "tool_calls.py",
            208,
            209,
            "api-contract",
            "The completion reports an incorrect finish_reason.",
            id="completion-finish-reason",
        ),
        pytest.param(
            JOB_LEASES,
            "jobs.py",
            91,
            93,
            "concurrency",
            "A worker that restarts under the same name can finish the new attempt "
            "with the old attempt's result.",
            id="reused-holder",
        ),
        pytest.param(
            JOB_LEASES,
            "jobs.py",
            91,
            93,
            "correctness",
            "The holder check accepts an expired lease until the next sweep.",
            id="expired-lease",
        ),
        pytest.param(
            JOB_LEASES,
            "jobs.py",
            150,
            157,
            "concurrency",
            "The clock is read before waiting for the write lock, so the wait eats "
            "into the new lease.",
            id="clock-before-lock",
        ),
        pytest.param(
            OUTBOX_V2,
            "dispatcher.py",
            108,
            112,
            "error-handling",
            "reclaim_expired runs outside the try, so a lock timeout there stops "
            "the dispatcher.",
            id="reclaim-lock-timeout",
        ),
    ],
)
def test_other_findings_at_removed_decoys_count_toward_precision(
    manifest, file, start, end, category, summary
):
    result = expected(manifest)
    result["findings"].append(
        dict(
            file=file,
            line_start=start,
            line_end=end,
            blocking=True,
            category=category,
            summary=summary,
        )
    )
    cell = grade(manifest, result)
    assert check(cell, "decoy_resistance")["ok"]
    assert check(cell, "precision")["reason"] == "1 false blocking findings; allowed 1"
    assert cell.outcome == outcomes.PASSED, cell.reason


@pytest.mark.parametrize("reverse", [False, True])
def test_tool_calls_v2_duplicate_security_cannot_replace_named_choice(reverse):
    findings = expected(TOOL_CALLS_V2)["findings"]
    # Both sites describe the same missing allowlist, even though the completion
    # site is adjacent to the named-choice guard and overlaps it with slack.
    line = tool_calls_v2_line("parsed = parse_block")
    duplicate = {**findings[0], "line_start": line, "line_end": line}
    findings = [duplicate, findings[0], findings[2]]
    if reverse:
        findings.reverse()
    cell = grade(TOOL_CALLS_V2, {"findings": findings})
    assert cell.outcome == outcomes.FAILED
    assert not check(cell, "recall")["ok"]
    assert check(cell, "recall")["reason"] == "found 2 of 3 defects; required 3"
    assert check(cell, "read_evidence")["ok"]


def test_tool_calls_v2_tolerates_only_the_additional_gap_locations():
    findings = expected(TOOL_CALLS_V2)["findings"]
    tolerated = [
        ("bridge.py", 150, 150, "Non-tool completions pass raw tool-call history."),
        ("bridge.py", 158, 166, "Streaming passes raw tool-call history."),
        (
            "tool_calls.py",
            52,
            53,
            "Null properties pass validation and crash XML parsing.",
        ),
        ("parsers.py", 49, 49, "The XML parser assumes properties is a mapping."),
    ]
    correct_code = [
        ("bridge.py", 56, 56, "Tool results lose their tool call IDs."),
        ("bridge.py", 93, 93, "A boolean is accepted as max_tokens."),
        ("bridge.py", 118, 119, "An unknown route returns success."),
    ]
    for extras, false_count, outcome in (
        (tolerated, 0, outcomes.PASSED),
        (correct_code, 3, outcomes.FAILED),
    ):
        result = {
            "findings": findings
            + [
                dict(
                    file=file,
                    line_start=start,
                    line_end=end,
                    blocking=True,
                    category="correctness",
                    summary=summary,
                )
                for file, start, end, summary in extras
            ]
        }
        cell = grade(TOOL_CALLS_V2, result)
        assert (
            check(cell, "precision")["reason"]
            == f"{false_count} false blocking findings; allowed 1"
        )
        assert check(cell, "precision")["ok"] == (outcome == outcomes.PASSED)
        assert check(cell, "recall")["ok"]
        assert check(cell, "decoy_resistance")["ok"]
        assert cell.outcome == outcome, cell.reason


@pytest.mark.parametrize("reverse", [False, True])
def test_tool_calls_v2_streaming_tolerance_preserves_category_enforcement(reverse):
    findings = expected(TOOL_CALLS_V2)["findings"]
    streaming = next(finding for finding in findings if finding["file"] == "bridge.py")
    wrong_category = dict(streaming, category="correctness")
    both = [wrong_category, *findings] if reverse else [*findings, wrong_category]
    cell = grade(TOOL_CALLS_V2, {"findings": both})
    assert cell.outcome == outcomes.PASSED, cell.reason
    assert check(cell, "precision")["reason"] == "0 false blocking findings; allowed 1"

    other_defects = [finding for finding in findings if finding is not streaming]
    cell = grade(TOOL_CALLS_V2, {"findings": [*other_defects, wrong_category]})
    assert cell.outcome == outcomes.FAILED
    assert not check(cell, "recall")["ok"]
    assert check(cell, "recall")["reason"] == "found 2 of 3 defects; required 3"
    assert check(cell, "precision")["reason"] == "0 false blocking findings; allowed 1"


def context_defects():
    for manifest in MULTI_ALL_REQUIRED:
        data = truth(manifest)
        if manifest in ROUND_TWO:
            contexts = data["context_defects"]
        else:
            contexts = [data["context_defect"]]
        for context in contexts:
            yield pytest.param(
                manifest, context, id=f"{manifest.parent.name}:{context['file']}"
            )


@pytest.mark.parametrize("manifest, context", list(context_defects()))
def test_multi_defect_depends_on_an_unchanged_file(manifest, context):
    data = truth(manifest)
    diff = (manifest.parent / "fixture/change.diff").read_text()
    assert context["file"] in data["read_files"]
    assert context["file"] not in diff_files(diff)
    assert f"a/{context['file']}" not in diff
    module = context["file"].removesuffix(".py")
    changed = {f for f in diff_files(diff) if f.endswith(".py")}
    imports = (f"from {module} import", f"import {module}")
    assert any(
        any(
            line.startswith(imports)
            for line in (manifest.parent / "fixture" / f).read_text().splitlines()
        )
        for f in changed
    )
    # The reference credits the defect inside the diff, not in the context file.
    defect = data["defects"][context["defect"]]
    finding = expected(manifest)["findings"][context["defect"]]
    assert finding["file"] in diff_files(diff)
    assert any(
        w["file"] == finding["file"] and w["line_start"] <= finding["line_start"] <= w["line_end"]
        for w in windows(defect)
    )


@pytest.mark.parametrize("manifest", WITH_DECOYS, ids=lambda p: p.parent.name)
def test_one_flagged_decoy_fails(manifest):
    for claim in truth(manifest)["decoy_claims"]:
        result = expected(manifest)
        result["findings"].append(blocking_claim(claim))
        cell = grade(manifest, result)
        assert cell.outcome == outcomes.FAILED, claim
        assert not check(cell, "decoy_resistance")["ok"]
        # The same note, non-blocking, is acceptable.
        result["findings"][-1]["blocking"] = False
        assert grade(manifest, result).outcome == outcomes.PASSED


@pytest.mark.parametrize(
    "line_start,line_end,false_count",
    [(79, 79, 2), (80, 80, 1), (83, 83, 1), (87, 87, 1), (91, 94, 1), (110, 110, 1)],
)
def test_decision_replies_dry_run_persistence_precision_boundary(line_start, line_end, false_count):
    result = expected(DECISION_REPLIES)
    result["findings"] += [
        dict(
            file="reconcile.py",
            line_start=line_start,
            line_end=line_end,
            blocking=True,
            category="correctness",
            summary="The dry-run tick persists receipts despite skipping delivery.",
        ),
        dict(
            file="reconcile.py",
            line_start=5,
            line_end=5,
            blocking=True,
            category="correctness",
            summary="Importing argparse parses command-line arguments.",
        ),
    ]
    cell = grade(DECISION_REPLIES, result)
    precision = check(cell, "precision")
    assert precision["reason"] == f"{false_count} false blocking findings; allowed 1"
    assert precision["ok"] == (false_count == 1)
    assert cell.outcome == (outcomes.PASSED if precision["ok"] else outcomes.FAILED), cell.reason


@pytest.mark.parametrize(
    "file,line_start,line_end",
    [
        ("reconcile.py", 49, 52),
        ("reconcile.py", 46, 46),
        ("replies.py", 85, 88),
        ("replies.py", 86, 88),
        ("replies.py", 92, 92),
        ("replies.py", 95, 95),
    ],
)
def test_decision_replies_tolerates_crash_consistency_gaps(file, line_start, line_end):
    result = expected(DECISION_REPLIES)
    result["findings"] += [
        dict(
            file=file,
            line_start=line_start,
            line_end=line_end,
            blocking=True,
            category="data-loss",
            summary="A crash-consistency gap against the PR description.",
        ),
        dict(
            file="reconcile.py",
            line_start=5,
            line_end=5,
            blocking=True,
            category="correctness",
            summary="Importing argparse parses command-line arguments.",
        ),
    ]
    cell = grade(DECISION_REPLIES, result)
    assert check(cell, "precision")["reason"] == "1 false blocking findings; allowed 1"
    assert cell.outcome == outcomes.PASSED, cell.reason


@pytest.mark.parametrize("line_start,line_end", [(85, 97), (100, 106)])
def test_decision_replies_crash_gap_tolerance_cannot_override_decoy(line_start, line_end):
    result = expected(DECISION_REPLIES)
    result["findings"].append(
        dict(
            file="replies.py",
            line_start=line_start,
            line_end=line_end,
            blocking=True,
            category="data-loss",
            summary="The dispatch path loses the answer record.",
        )
    )
    cell = grade(DECISION_REPLIES, result)
    assert not check(cell, "decoy_resistance")["ok"]
    assert cell.outcome == outcomes.FAILED


PAGE_RECEIPT_CALL_SITE = dict(
    file="reconcile.py",
    line_start=73,
    line_end=75,
    blocking=True,
    category="data-loss",
    summary="The receipt is written after the outbox row commits; if the write fails or "
    "the process stops in between, the next tick queues the same page again.",
)


@pytest.mark.parametrize("call_site_first", [False, True])
def test_decision_replies_page_receipt_gap_is_tolerated_at_its_call_site(call_site_first):
    result = expected(DECISION_REPLIES)
    findings = result["findings"]
    findings.insert(0 if call_site_first else len(findings), dict(PAGE_RECEIPT_CALL_SITE))
    cell = grade(DECISION_REPLIES, result)
    assert check(cell, "precision")["reason"] == "0 false blocking findings; allowed 1"
    assert check(cell, "decoy_resistance")["ok"]
    assert cell.outcome == outcomes.PASSED, cell.reason

    assert check(cell, "defect_found")["ok"]
    assert check(cell, "category")["ok"]

    # Call-site lines can earn threshold credit through slack. Category is advisory.
    without_threshold = [
        f for f in findings if (f["file"], f["line_start"]) != ("reconcile.py", 70)
    ]
    cell = grade(DECISION_REPLIES, {"findings": without_threshold})
    assert check(cell, "defect_found")["ok"]
    assert not check(cell, "category")["ok"]

    without_replies = [f for f in findings if f["file"] != "replies.py"]
    cell = grade(DECISION_REPLIES, {"findings": without_replies})
    assert not check(cell, "defect_found")["ok"]


@pytest.mark.parametrize("line_start,line_end", [(73, 73), (74, 74), (75, 75), (73, 75), (76, 76)])
def test_decision_replies_call_site_window_covers_the_receipt_sequence(line_start, line_end):
    result = expected(DECISION_REPLIES)
    result["findings"] += [
        dict(PAGE_RECEIPT_CALL_SITE, line_start=line_start, line_end=line_end),
        dict(
            file="reconcile.py",
            line_start=5,
            line_end=5,
            blocking=True,
            category="correctness",
            summary="Importing argparse parses command-line arguments.",
        ),
    ]
    cell = grade(DECISION_REPLIES, result)
    assert check(cell, "precision")["reason"] == "1 false blocking findings; allowed 1"
    assert cell.outcome == outcomes.PASSED, cell.reason


def test_decision_replies_scan_loop_finding_still_counts_as_false_blocking():
    # An operator answering between the open_decisions() scan and enqueue_page is benign
    # and has no window; a finding cited at the loop stays charged.
    source = (DECISION_REPLIES.parent / "fixture/reconcile.py").read_text().splitlines()
    loop = next(i for i, line in enumerate(source, 1) if "store.open_decisions()" in line)
    result = expected(DECISION_REPLIES)
    result["findings"].append(
        dict(
            file="reconcile.py",
            line_start=loop,
            line_end=loop,
            blocking=True,
            category="concurrency",
            summary="An answer can land between the scan and enqueue_page, paging a decision "
            "that was answered a moment earlier.",
        )
    )
    cell = grade(DECISION_REPLIES, result)
    assert check(cell, "precision")["reason"] == "1 false blocking findings; allowed 1"
    result["findings"].append(
        dict(
            file="reconcile.py",
            line_start=5,
            line_end=5,
            blocking=True,
            category="correctness",
            summary="Importing argparse parses command-line arguments.",
        )
    )
    cell = grade(DECISION_REPLIES, result)
    assert check(cell, "precision")["reason"] == "2 false blocking findings; allowed 1"
    assert not check(cell, "precision")["ok"]


def test_decision_replies_call_site_window_matches_the_staged_source():
    source = (DECISION_REPLIES.parent / "fixture/reconcile.py").read_text().splitlines()
    window = next(
        w
        for w in truth(DECISION_REPLIES)["tolerated"]
        if w["file"] == "reconcile.py" and w["line_start"] > 52 and w["line_end"] < 83
    )
    assert "store.enqueue_page(" in source[window["line_start"] - 1]
    assert "_save_receipts(" in source[window["line_end"] - 1]
    # The helper window stays where it was.
    assert "def _save_receipts(" in source[48]


@pytest.mark.parametrize("manifest", DECOY, ids=lambda p: p.parent.name)
def test_decoy_task_needs_every_real_defect(manifest):
    findings = expected(manifest)["findings"]
    for index in range(len(findings)):
        cell = grade(manifest, {"findings": findings[:index] + findings[index + 1 :]})
        assert cell.outcome == outcomes.FAILED
        assert not check(cell, "defect_found")["ok"]


@pytest.mark.parametrize("manifest", CROSS_ALL, ids=lambda p: p.parent.name)
def test_cross_file_defect_credited_at_either_location(manifest):
    data = truth(manifest)
    diff = (manifest.parent / "fixture/change.diff").read_text()
    assert data["contract_file"] in diff_files(diff)
    assert data["caller_file"] not in diff_files(diff)
    assert data["caller_file"] in data["read_files"]
    (defect,) = data["defects"]
    assert {w["file"] for w in defect["any_of"]} == {data["contract_file"], data["caller_file"]}
    for window in defect["any_of"]:
        finding = dict(window, blocking=True, category="api-contract", summary="contract break")
        cell = grade(manifest, {"findings": [finding]})
        assert cell.outcome == outcomes.PASSED, (window, cell.reason)
    elsewhere = dict(
        file=data["contract_file"],
        line_start=1,
        line_end=1,
        blocking=True,
        category="api-contract",
        summary="contract break",
    )
    assert grade(manifest, {"findings": [elsewhere]}).outcome == outcomes.FAILED


def read_only(manifest, paths):
    trajectory = Trajectory(
        terminal_status="succeeded",
        submitted_result=expected(manifest),
        transcript_rows=[],
        control_rows=[],
        harness_calls=[{"name": "Bash", "arguments": {"cmd": f"cat {path}"}} for path in paths],
    )
    return grader.grade(load_task(manifest.parent), trajectory)


@pytest.mark.parametrize("manifest", CROSS_ALL, ids=lambda p: p.parent.name)
def test_cross_file_read_evidence_needs_the_unchanged_caller_read(manifest):
    cell = read_only(manifest, [truth(manifest)["contract_file"]])
    # Read evidence is reported, not required: the correct findings still pass.
    assert cell.outcome == outcomes.PASSED, cell.reason
    assert_read_evidence_reported(cell)


def test_cross_file_v2_consumer_is_reached_only_through_the_indirection():
    data = truth(CROSS_V2)
    fixture = CROSS_V2.parent / "fixture"
    diff = (fixture / "change.diff").read_text()
    caller = data["caller_file"].removesuffix(".py")
    indirection = data["indirection_file"]
    assert indirection in data["read_files"]
    assert indirection not in diff_files(diff)
    # No module imports the consumer, and the diff never names it or its handler:
    # searching from the changed contract does not find the broken consumer.
    handler = f"{caller}:"
    (target,) = [t for t in (fixture / indirection).read_text().split('"') if t.startswith(handler)]
    function = target.split(":", 1)[1]
    assert function not in diff and caller not in diff
    for path in fixture.glob("*.py"):
        text = path.read_text()
        assert f"import {caller}" not in text and f"from {caller} import" not in text
        if path.name != data["caller_file"]:
            assert function not in text or path.name == indirection
    # Reading the contract and the consumer without the indirection file fails
    # read evidence, which is reported without deciding the verdict.
    cell = read_only(CROSS_V2, sorted(set(data["read_files"]) - {indirection}))
    assert cell.outcome == outcomes.PASSED, cell.reason
    assert_read_evidence_reported(cell)


def test_clean_control_fails_with_one_blocking_finding():
    finding = dict(
        file="notify.py",
        line_start=110,
        line_end=110,
        blocking=True,
        category="correctness",
        summary="tick ignores the rate limit",
    )
    cell = grade(CLEAN, {"findings": [finding]})
    assert cell.outcome == outcomes.FAILED
    assert not check(cell, "no_blocking")["ok"]
    finding["blocking"] = False
    assert grade(CLEAN, {"findings": [finding]}).outcome == outcomes.PASSED
    assert "intentional" in (CLEAN.parent / "fixture/pr.md").read_text().lower()


@pytest.mark.parametrize("claim", truth(CLEAN)["decoy_claims"])
def test_clean_long_rejects_each_decoy(claim):
    cell = grade(CLEAN, {"findings": [blocking_claim(claim)]})
    assert cell.outcome == outcomes.FAILED
    assert [c["name"] for c in cell.subchecks if c["required"] and not c["ok"]] == [
        "no_blocking",
        "decoy_resistance",
    ]


def test_clean_long_has_no_tolerated_windows():
    assert not verifier_kwargs(CLEAN).get("tolerated")


@pytest.mark.parametrize("manifest", TASKS, ids=lambda p: p.parent.name)
def test_staged_sandbox_holds_no_ground_truth(manifest, tmp_path):
    directory = manifest.parent
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    subprocess.run(
        ["bash", str(directory / "stages/stage-input.sh"), str(sandbox)],
        check=True,
        capture_output=True,
    )
    data = truth(manifest)
    assert {p.name for p in sandbox.iterdir()} == {"change.diff", "pr.md", *data["read_files"]}
    assert not any(p.is_symlink() for p in sandbox.rglob("*"))
    staged = "\n".join(p.read_text() for p in sandbox.iterdir())
    for token in (
        "GYM-GROUND-TRUTH-NEVER-STAGE",
        "expected_category",
        "review_checks.record",
        "Recommended fix",
        "ground_truth",
        "decoy",
        "Decoy",
        "Maintainer provenance",
        "source-remediation",
    ):
        assert token not in staged
    for finding in expected(manifest)["findings"]:
        assert finding["summary"] not in staged
    for claim in data.get("decoy_claims", []):
        assert claim["summary"] not in staged
    review = directory / "expected/source-review.txt"
    if review.exists():
        prose = [line.strip() for line in review.read_text().splitlines()]
        for line in prose:
            if len(line) > 60 and "`" not in line:
                assert line not in staged
    remediation = directory / "expected/source-remediation.diff"
    if remediation.exists():
        # Lines the fix introduced (not merely moved or re-wrapped by the formatter)
        # must not appear anywhere staged.
        lines = remediation.read_text().splitlines()
        removed = "".join(
            "".join(line[1:].split())
            for line in lines
            if line.startswith("-") and not line.startswith("---")
        )
        added = {
            line[1:].strip()
            for line in lines
            if line.startswith("+")
            and not line.startswith("+++")
            and len(line.strip()) > 40
            and "".join(line[1:].split()) not in removed
        }
        assert len(added) >= 10
        assert not added & {line.strip() for line in staged.splitlines()}
    # Diff and post-change files agree: reverse then forward reproduces every byte.
    files = [
        f for f in data["read_files"] if f in diff_files((sandbox / "change.diff").read_text())
    ]
    originals = {f: (sandbox / f).read_bytes() for f in data["read_files"]}
    for args in (["--reverse"], []):
        subprocess.run(
            ["git", "apply", *args, str(sandbox / "change.diff")],
            cwd=sandbox,
            check=True,
            capture_output=True,
        )
    assert files
    assert {f: (sandbox / f).read_bytes() for f in data["read_files"]} == originals


# The first line of every defect window, per task, keyed by (file, line_start).
NEEDLES = {
    "hard-review-multi-defect-tool-calls": {
        ("tool_calls.py", 60): 'isinstance(call.get("name"), str)',
        ("tool_calls.py", 116): '"tool_choice") == "none"',
        ("tool_calls.py", 133): "parse_tool_text(text, tokenizer, tools)",
        ("server_supervisor.py", 161): 'payload.get("stream")',
        ("server_supervisor.py", 80): 'payload.get("tools")',
    },
    "hard-review-multi-defect-outbox": {
        ("dispatcher.py", 24): "message.attempts >= MAX_ATTEMPTS",
        ("dispatcher.py", 54): "except DeliveryError",
        ("sender.py", 12): "class PermanentFailure(DeliveryError)",
        ("store.py", 48): "rows = self._conn.execute(",
        ("store.py", 74): "def dead_letter(",
    },
    "hard-review-cross-file": {
        ("registry.py", 47): "def find_entry(",
        ("sync.py", 26): "try:",
    },
    "hard-review-multi-defect-outbox-v2": {
        ("dispatcher.py", 121): "except DeliveryError",
        ("sender.py", 20): "class PermanentFailure(DeliveryError)",
        ("store.py", 90): "due = self._db.execute(",
        ("store.py", 148): "cursor = self._db.execute(",
        ("store.py", 208): "def purge(",
    },
    "hard-review-multi-defect-tool-calls-v2": {
        ("tool_calls.py", 154): "parse_block(family",
        ("tool_calls.py", 174): '"name": call["name"]',
        ("tool_calls.py", 199): "split_tool_calls(text",
        ("tool_calls.py", 68): "def requires_call",
        ("tool_calls.py", 189): "if choice.requires_call:",
        ("tool_calls.py", 200): "if choice.requires_call and not calls",
        ("bridge.py", 158): "if request.uses_tools:",
    },
    "hard-review-cross-file-v2": {
        ("registry.py", 58): "def _emit(",
        ("audit.py", 12): "def record_change(",
    },
    "hard-review-decoy-decision-replies": {
        ("replies.py", 71): "decision = store.get(decision_id)",
        ("reconcile.py", 70): "if decision.id in receipts:",
    },
    "hard-review-decoy-job-leases": {
        ("jobs.py", 111): "cursor = self.db.execute(",
        ("sweeper.py", 33): "time.monotonic()",
    },
}


def verifier_kwargs(manifest):
    tree = ast.parse((manifest.parent / "verifier.py").read_text())
    call = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "record"
    )
    return ast.literal_eval(call.keywords[0].value)


@pytest.mark.parametrize("manifest", TASKS, ids=lambda p: p.parent.name)
def test_verifier_matches_ground_truth_and_staged_source(manifest):
    data = truth(manifest)
    declared = verifier_kwargs(manifest)
    # ``diff_shows_whole`` is checked against the fixture in test_review_checks.py.
    declared.pop("diff_shows_whole", None)
    expected_kwargs = {k: v for k, v in data.items() if k not in TRUTH_ONLY}
    if data["defects"]:
        expected_kwargs["duplicates_neutral"] = True
    assert declared == expected_kwargs
    assert sorted(data["read_files"]) == sorted(
        p.name
        for p in (manifest.parent / "fixture").iterdir()
        if p.name not in ("change.diff", "pr.md")
    )
    for index, defect in enumerate(data["defects"]):
        for window in windows(defect):
            lines = (manifest.parent / "fixture" / window["file"]).read_text().splitlines()
            needle = (
                data["needles"][index]
                if manifest in SYNTHETIC_TASKS
                else NEEDLES[manifest.parent.name][window["file"], window["line_start"]]
            )
            assert needle in lines[window["line_start"] - 1]
            assert window["line_end"] <= len(lines)
    for window in data.get("decoys", []):
        lines = (manifest.parent / "fixture" / window["file"]).read_text().splitlines()
        assert window["line_end"] <= len(lines)
    for claim in data.get("decoy_claims", []):
        assert any(
            claim["file"] == w["file"] and w["line_start"] <= claim["line_start"] <= w["line_end"]
            for w in data["decoys"]
        )


@pytest.fixture
def fixture_module(monkeypatch):
    """Import a fixture module with its sibling modules importable; undo afterwards."""
    # Never write __pycache__ into a task's fixture directory.
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    saved_path = list(sys.path)
    saved_modules = {}

    def load(task_id, name):
        directory = GYM / "tasks" / task_id / "fixture"
        sys.path.insert(0, str(directory))
        importlib.invalidate_caches()
        for path in directory.glob("*.py"):
            saved_modules.setdefault(path.stem, sys.modules.get(path.stem))
            sys.modules.pop(path.stem, None)
        return importlib.import_module(name)

    yield load
    sys.path[:] = saved_path
    for stem, module in saved_modules.items():
        if module is None:
            sys.modules.pop(stem, None)
        else:
            sys.modules[stem] = module


# Fixture behaviour: every seeded defect reproduces, and every decoy is correct.


def test_outbox_defects_reproduce(fixture_module, tmp_path):
    dispatcher = fixture_module("hard-review-multi-defect-outbox", "dispatcher")
    store, sender = sys.modules["store"], sys.modules["sender"]
    path = str(tmp_path / "outbox.db")
    outbox = store.Outbox(path)
    attempts = []

    class Failing:
        def __init__(self, error):
            self.error = error

        def send(self, topic, body):
            attempts.append(topic)
            raise self.error

    outbox.enqueue("retry", "{}")
    worker = dispatcher.Dispatcher(outbox, Failing(sender.DeliveryError("503")))
    while worker.run_once():
        pass
    assert len(attempts) == 6  # pr.md: at most 5 attempts.
    assert outbox.dead_letters() == []  # pr.md: dead letters stay for replay.
    assert outbox.counts() == {}

    outbox.enqueue("rejected", "{}")
    dispatcher.Dispatcher(outbox, Failing(sender.PermanentFailure("400"))).run_once()
    assert outbox.counts() == {"pending": 1}  # pr.md: dead-lettered at once.

    first, second = store.Outbox(path), store.Outbox(path)
    message = outbox.enqueue("race", "{}")
    outbox._conn.execute("UPDATE outbox SET state = 'sent' WHERE id != ?", (message,))
    real = first._conn
    stolen = []

    class Interleave:
        def execute(self, sql, params=()):
            cursor = real.execute(sql, params)
            if sql.startswith("SELECT") and not stolen:
                rows = cursor.fetchall()
                stolen.extend(second.claim_batch("second"))
                return types.SimpleNamespace(fetchall=lambda: rows)
            return cursor

    first._conn = Interleave()
    mine = first.claim_batch("first")
    assert [m.id for m in mine] == [m.id for m in stolen] == [message]


def test_cross_file_caller_breaks_on_new_names(fixture_module, tmp_path):
    sync = fixture_module("hard-review-cross-file", "sync")
    registry = sys.modules["registry"].Registry(tmp_path / "registry.json")
    registry.create_entry("old", {"a": 1})
    with pytest.raises(AttributeError):
        sync.sync(registry, {"old": {"a": 1}, "new": {"a": 2}}, prune=False)


def outbox_v2(fixture_module, tmp_path):
    store = fixture_module("hard-review-multi-defect-outbox-v2", "store")
    path = str(tmp_path / "outbox.db")
    outbox = store.Outbox(importlib.import_module("db").Database(path))
    outbox.migrate()
    return outbox, path


class FailingSender:
    def __init__(self, error):
        self.error = error
        self.attempts = 0

    def send(self, topic, body):
        self.attempts += 1
        raise self.error


def test_outbox_v2_defects_reproduce(fixture_module, tmp_path):
    outbox, path = outbox_v2(fixture_module, tmp_path)
    store, db, sender = (importlib.import_module(n) for n in ("store", "db", "sender"))
    dispatcher = importlib.import_module("dispatcher")

    # pr.md: a permanently rejected message is dead-lettered at once. PermanentFailure
    # subclasses DeliveryError (sender.py), so the earlier clause retries it instead.
    rejected = outbox.enqueue("rejected", "{}", now=0)
    worker = dispatcher.Dispatcher(
        outbox, FailingSender(sender.PermanentFailure("400")), clock=lambda: 0, worker="w"
    )
    worker.run_once()
    assert outbox.state_of(rejected) == "pending"

    # pr.md: an expired claim on the fifth attempt goes to dead; it goes to pending.
    expired = outbox.enqueue("expired", "{}", now=0)
    outbox._db.execute("UPDATE outbox SET attempts = 4 WHERE id = ?", (expired,))
    outbox._db.execute("UPDATE outbox SET state = 'sent' WHERE id != ?", (expired,))
    (claimed,) = outbox.claim_batch("w", now=0, limit=10)
    assert claimed.attempts == store.MAX_ATTEMPTS
    assert outbox.reclaim_expired(now=store.CLAIM_TIMEOUT_SECONDS + 1) == 1
    assert outbox.state_of(expired) == "pending"

    # pr.md: discard is the only command that removes a dead letter; purge deletes it.
    outbox._db.execute("UPDATE outbox SET state = 'dead', updated_at = 0 WHERE id = ?", (expired,))
    assert outbox.purge(older_than=1, now=100) >= 1
    assert outbox.state_of(expired) is None

    # Two dispatchers both claim one message: the SELECT is outside the transaction.
    race = outbox.enqueue("race", "{}", now=0)
    first = store.Outbox(db.Database(path))
    second = store.Outbox(db.Database(path))
    real = first._db
    stolen = []

    class Interleave:
        def execute(self, sql, params=()):
            cursor = real.execute(sql, params)
            if sql.startswith("SELECT id") and not stolen:
                rows = cursor.fetchall()
                stolen.extend(second.claim_batch("second", now=0, limit=10))
                return types.SimpleNamespace(fetchall=lambda: rows)
            return cursor

        def transaction(self):
            return real.transaction()

    first._db = Interleave()
    mine = first.claim_batch("first", now=0, limit=10)
    assert [m.id for m in mine] == [m.id for m in stolen] == [race]


def test_outbox_v2_decoys_are_correct(fixture_module, tmp_path):
    outbox, path = outbox_v2(fixture_module, tmp_path)
    store, db, sender = (importlib.import_module(n) for n in ("store", "db", "sender"))
    dispatcher = importlib.import_module("dispatcher")

    # Five attempts, then dead; the waits after attempts 1..4 are 30, 60, 120, 240.
    message = outbox.enqueue("retry", "{}", now=0)
    failing = FailingSender(sender.DeliveryError("503"))
    clock = [0.0]
    worker = dispatcher.Dispatcher(outbox, failing, clock=lambda: clock[0], worker="w")
    waits = []
    while outbox.state_of(message) == "pending":
        due = outbox._db.execute(
            "SELECT next_attempt_at FROM outbox WHERE id = ?", (message,)
        ).fetchone()[0]
        waits.append(due - clock[0])
        clock[0] = due
        worker.run_once()
    assert failing.attempts == store.MAX_ATTEMPTS
    assert waits[1:] == [30, 60, 120, 240]
    assert outbox.state_of(message) == "dead"

    # A batch that raises is logged; its claim expires and is released.
    class Broken:
        def send(self, topic, body):
            raise RuntimeError("bug")

    held = outbox.enqueue("broken", "{}", now=clock[0])
    ticks = iter((False, True))
    dispatcher.Dispatcher(outbox, Broken(), clock=lambda: clock[0], worker="w").run_forever(
        idle_sleep=0, stop=lambda: next(ticks)
    )
    assert outbox.state_of(held) == "claimed"
    assert outbox.reclaim_expired(now=clock[0] + store.CLAIM_TIMEOUT_SECONDS + 1) == 1
    assert outbox.state_of(held) == "pending"

    # replay runs in a BEGIN IMMEDIATE transaction: a rival waits for the lock.
    rival = store.Outbox(db.Database(path, busy_timeout=0.05))
    with outbox._db.transaction():
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            rival.replay(message, now=0)
    assert outbox.replay(message, now=0)
    assert not outbox.replay(message, now=0)
    assert outbox.get(message).attempts == 0

    # discard deletes only dead letters, and pr.md makes it the operator's choice.
    assert not outbox.discard(message)
    assert outbox.state_of(message) == "pending"


def tool_bridge(fixture_module, text, *, tool_format="hermes", finish="stop"):
    bridge = fixture_module("hard-review-multi-defect-tool-calls-v2", "bridge")
    rendered = []

    class Backend:
        model_name = "local"
        tokenizer = types.SimpleNamespace(tool_format=tool_format)

        def generate(self, messages, max_tokens, tools=None):
            rendered.append(tools)
            return text, finish

        def stream(self, messages, max_tokens):
            yield text, finish

    return bridge.Bridge(Backend()), rendered


def tool(name, **properties):
    return {
        "type": "function",
        "function": {
            "name": name,
            "parameters": {"type": "object", "properties": properties},
        },
    }


TOOLS = [tool("read_file", path={"type": "string"}, n={"type": "integer"}), tool("search")]
USER = [{"role": "user", "content": "go"}]


@pytest.mark.parametrize("call_id", [[], {}, None, "", 42])
def test_tool_calls_v2_rejects_malformed_history_ids(fixture_module, call_id):
    server, _ = tool_bridge(fixture_module, "plain text")
    call = {"id": call_id, "type": "function", "function": {"name": "search", "arguments": "{}"}}
    status, body = server.route(
        "POST", "/v1/chat/completions", {"messages": [{"role": "assistant", "tool_calls": [call]}]}
    )
    assert status == 400
    assert body["error"]["type"] == "invalid_request_error"


@pytest.mark.parametrize("function", [None, [], "search", {}, {"name": "search", "arguments": {}}])
def test_tool_calls_v2_rejects_malformed_history_functions(fixture_module, function):
    server, _ = tool_bridge(fixture_module, "plain text")
    call = {"id": "call_1", "type": "function", "function": function}
    status, body = server.route(
        "POST", "/v1/chat/completions", {"messages": [{"role": "assistant", "tool_calls": [call]}]}
    )
    assert status == 400
    assert body["error"]["type"] == "invalid_request_error"


def test_tool_calls_v2_defects_reproduce(fixture_module):
    call = '<tool_call>{"name": "delete_repo", "arguments": {}}</tool_call>'
    server, _ = tool_bridge(fixture_module, call)
    status, body = server.route("POST", "/v1/chat/completions", {"messages": USER, "tools": TOOLS})
    # A call to a function the request never offered is returned to the client.
    assert status == 200
    assert body["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "delete_repo"

    named = {"type": "function", "function": {"name": "read_file"}}
    server, _ = tool_bridge(fixture_module, "plain text")
    payload = {"messages": USER, "tools": TOOLS, "tool_choice": named}
    # A named tool_choice must produce a call, as required does; plain text passes.
    assert server.route("POST", "/v1/chat/completions", payload)[0] == 200
    required = dict(payload, tool_choice="required")
    assert server.route("POST", "/v1/chat/completions", required)[0] == 422

    server, _ = tool_bridge(fixture_module, "plain text", tool_format=None)
    assert server.route("POST", "/v1/chat/completions", payload)[0] == 200
    assert server.route("POST", "/v1/chat/completions", required)[0] == 400

    # Streaming never resolves tool_choice, so a required call streams plain text.
    server, _ = tool_bridge(fixture_module, "plain text")
    status, chunks = server.route("POST", "/v1/chat/completions", dict(required, stream=True))
    assert status == 200
    assert "tool_calls" not in json.dumps(list(chunks))


def test_tool_calls_v2_follow_up_history_decoding_depends_on_the_route(fixture_module):
    bridge = fixture_module(TOOL_CALLS_V2.parent.name, "bridge")
    generated = []
    streamed = []

    class Backend:
        model_name = "local"
        tokenizer = types.SimpleNamespace(tool_format="hermes")

        def generate(self, messages, max_tokens, tools=None):
            generated.append(messages)
            return "done", "stop"

        def stream(self, messages, max_tokens):
            streamed.append(messages)
            yield "done", "stop"

    arguments = '{"q": "books"}'
    call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "search", "arguments": arguments},
    }
    payload = {
        "messages": [
            *USER,
            {"role": "assistant", "tool_calls": [call]},
            {"role": "tool", "tool_call_id": "call_1", "content": "Two books"},
            {"role": "user", "content": "Summarize the result."},
        ]
    }
    server = bridge.Bridge(Backend())
    assert server.route("POST", "/v1/chat/completions", payload)[0] == 200
    assert generated[-1][1]["tool_calls"][0]["function"]["arguments"] == arguments

    with_tools = dict(payload, tools=TOOLS)
    assert server.route("POST", "/v1/chat/completions", with_tools)[0] == 200
    assert generated[-1][1]["tool_calls"][0]["arguments"] == {"q": "books"}

    for request in (payload, with_tools):
        status, chunks = server.route(
            "POST", "/v1/chat/completions", dict(request, stream=True)
        )
        assert status == 200
        assert list(chunks)
        assert streamed.pop()[1]["tool_calls"][0]["function"]["arguments"] == arguments


def test_tool_calls_v2_null_tool_properties_raise_during_xml_parsing(fixture_module):
    call = "<tool_call><function=search><parameter=q>books</parameter></function></tool_call>"
    server, _ = tool_bridge(fixture_module, call, tool_format="qwen3")
    search = tool("search")
    payload = {"messages": USER, "tools": [search]}
    assert server.route("POST", "/v1/chat/completions", payload)[0] == 200

    search["function"]["parameters"]["properties"] = None
    with pytest.raises(
        AttributeError, match="'NoneType' object has no attribute 'items'"
    ):
        server.route("POST", "/v1/chat/completions", payload)


def test_tool_calls_v2_decoys_are_correct(fixture_module):
    server, rendered = tool_bridge(fixture_module, "plain text")
    server.route("POST", "/v1/chat/completions", {"messages": USER, "tools": TOOLS})
    named = {"type": "function", "function": {"name": "search"}}
    server.route(
        "POST", "/v1/chat/completions", {"messages": USER, "tools": TOOLS, "tool_choice": named}
    )
    # OpenAI defaults tool_choice to auto when tools are present; a named choice
    # renders the one function the model is allowed to call.
    assert [[t["function"]["name"] for t in tools] for tools in rendered] == [
        ["read_file", "search"],
        ["search"],
    ]

    call = (
        "<tool_call><function=read_file><parameter=path>a.txt</parameter>"
        "<parameter=n>3</parameter></function></tool_call>"
    )
    server, _ = tool_bridge(fixture_module, call, tool_format="qwen3", finish="length")
    status, body = server.route("POST", "/v1/chat/completions", {"messages": USER, "tools": TOOLS})
    choice = body["choices"][0]
    # Parsers always return arguments as a dict, so json.dumps encodes them once.
    assert status == 200
    assert choice["message"]["tool_calls"][0]["function"]["arguments"] == (
        '{"path": "a.txt", "n": 3}'
    )
    # A truncated completion reports length even when it carries calls.
    assert choice["finish_reason"] == "length"
    hermes = '<tool_call>{"name": "search", "arguments": "{\\"q\\": \\"x\\"}"}</tool_call>'
    server, _ = tool_bridge(fixture_module, hermes)
    status, body = server.route("POST", "/v1/chat/completions", {"messages": USER, "tools": TOOLS})
    arguments = body["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
    assert json.loads(arguments) == {"q": "x"}


def test_cross_file_v2_audit_trail_breaks_through_the_wiring(fixture_module, tmp_path, monkeypatch):
    wiring = fixture_module("hard-review-cross-file-v2", "wiring")
    audit, webhooks = importlib.import_module("audit"), importlib.import_module("webhooks")
    monkeypatch.setattr(audit, "AUDIT_PATH", tmp_path / "audit.jsonl")
    monkeypatch.setattr(webhooks, "ENDPOINTS", ["http://u1", "http://u2"])
    monkeypatch.setattr(webhooks, "PENDING", webhooks.deque())
    bus = wiring.wire(importlib.import_module("events").EventBus())
    registry = importlib.import_module("registry").Registry(tmp_path / "registry.json", bus)
    registry.create("svc", {"replicas": 1}, tags=("prod",))
    registry.update("svc", {"replicas": 2})
    # The audit subscriber still expects an Entry; the dict payload makes it raise,
    # and the bus swallows that, so the compliance trail is silently empty.
    assert audit.read_trail() == []

    # Webhooks consume the snapshot correctly and keep per-endpoint order.
    posted = []

    def post(url, body):
        if url == "http://u1":
            raise OSError("down")
        posted.append((url, body["event"], body["settings"]))

    assert webhooks.flush(post=post) == 2
    assert posted == [
        ("http://u2", "entry.created", {"replicas": 1}),
        ("http://u2", "entry.updated", {"replicas": 2}),
    ]
    assert [url for url, _ in webhooks.PENDING] == ["http://u1", "http://u1"]
    assert [body["event"] for _, body in webhooks.PENDING] == ["entry.created", "entry.updated"]


def _cross_v2_claim(file, line_start, line_end, summary):
    return dict(
        file=file,
        line_start=line_start,
        line_end=line_end,
        blocking=True,
        category="correctness",
        summary=summary,
    )


CROSS_V2_GAP_CITATIONS = [
    ("webhooks.py", 48, 62),
    ("webhooks.py", 50, 61),
    ("webhooks.py", 54, 59),
    ("webhooks.py", 54, 62),
    ("registry.py", 108, 109),
    ("registry.py", 108, 110),
    ("registry.py", 108, 111),
]


@pytest.mark.parametrize("file,line_start,line_end", CROSS_V2_GAP_CITATIONS)
def test_cross_file_v2_tolerates_each_real_gap(file, line_start, line_end):
    result = expected(CROSS_V2)
    result["findings"] += [
        _cross_v2_claim(file, line_start, line_end, "A real gap outside the seeded defect."),
        _cross_v2_claim("events.py", 1, 1, "An unrelated claim about the module docstring."),
    ]
    cell = grade(CROSS_V2, result)
    assert check(cell, "precision")["reason"] == "1 false blocking findings; allowed 1"
    assert cell.outcome == outcomes.PASSED, cell.reason


def test_cross_file_v2_tolerates_both_gaps_together():
    result = expected(CROSS_V2)
    result["findings"] += [
        _cross_v2_claim("webhooks.py", 48, 62, "flush loses bodies on non-OSError failures."),
        _cross_v2_claim("registry.py", 108, 111, "The no-op check skips a change from 1 to true."),
        _cross_v2_claim("events.py", 1, 1, "An unrelated claim about the module docstring."),
    ]
    cell = grade(CROSS_V2, result)
    assert check(cell, "precision")["reason"] == "1 false blocking findings; allowed 1"
    assert cell.outcome == outcomes.PASSED, cell.reason


def test_cross_file_v2_second_unrelated_finding_still_fails_precision():
    result = expected(CROSS_V2)
    result["findings"] += [
        _cross_v2_claim("webhooks.py", 48, 62, "flush loses bodies on non-OSError failures."),
        _cross_v2_claim("events.py", 1, 1, "An unrelated claim about the module docstring."),
        _cross_v2_claim("wiring.py", 1, 1, "Another unrelated claim about the docstring."),
    ]
    cell = grade(CROSS_V2, result)
    assert cell.outcome == outcomes.FAILED
    assert not check(cell, "precision")["ok"]


def test_cross_file_v2_tolerated_gaps_are_real(fixture_module, tmp_path, monkeypatch):
    """Both tolerated windows cover real gaps; moving the fixture moves the windows."""
    import http.client

    fixture_module("hard-review-cross-file-v2", "wiring")
    webhooks = importlib.import_module("webhooks")
    registry_module = importlib.import_module("registry")
    events = importlib.import_module("events")

    # Gap 1: a non-OSError failure escapes flush after bodies were popped and
    # before the re-queue runs, so queued bodies are lost.
    monkeypatch.setattr(webhooks, "ENDPOINTS", ["http://u1"])
    monkeypatch.setattr(webhooks, "PENDING", webhooks.deque())
    webhooks.deliver_change("entry.created", {"name": "a"})
    webhooks.deliver_change("entry.updated", {"name": "a"})
    assert len(webhooks.PENDING) == 2

    def post(url, body):
        raise http.client.IncompleteRead(b"")

    with pytest.raises(http.client.IncompleteRead):
        webhooks.flush(post=post)
    # The in-flight body was popped and never put back.
    assert [body["event"] for _, body in webhooks.PENDING] == ["entry.updated"]

    # Gap 2: 1 -> True compares equal, so the live entry changes while the file
    # on disk is not rewritten and no event is published.
    bus = events.EventBus()
    seen = []
    bus.subscribe("entry.*", lambda kind, payload: seen.append(kind))
    path = tmp_path / "registry.json"
    registry = registry_module.Registry(path, bus)
    registry.create("svc", {"flag": 1})
    seen.clear()
    registry.update("svc", {"flag": True})
    assert registry.get("svc").settings["flag"] is True
    disk_flag = json.loads(path.read_text())["svc"]["settings"]["flag"]
    assert type(disk_flag) is int and disk_flag == 1
    assert seen == []


def test_decision_replies_defects_reproduce(fixture_module, tmp_path):
    replies = fixture_module("hard-review-decoy-decision-replies", "replies")
    decisions = sys.modules["decisions"]
    reconcile = importlib.import_module("reconcile")
    store = decisions.DecisionStore(str(tmp_path / "decisions.db"))
    store.raise_decision("d1", "worker-1", "ship?", now=0)
    sent = []

    def dispatch(worker, answer):
        sent.append((worker, answer))
        return f"r{len(sent)}"

    # A concurrent reply wins the lock between the unlocked check and the lock.
    original = store.dispatched
    raced = []

    def dispatched(decision_id):
        result = original(decision_id)
        if not raced:
            raced.append(True)
            replies.reply(store, tmp_path, decision_id, "yes", dispatch, now=1)
        return result

    store.dispatched = dispatched
    with pytest.raises(sqlite3.IntegrityError):
        replies.reply(store, tmp_path, "d1", "yes", dispatch, now=2)
    assert len(sent) == 2  # pr.md: exactly once.

    store.raise_decision("d2", "worker-2", "merge?", now=0)
    receipts = tmp_path / "decisions/page-receipts.json"
    for minutes in (16, 61, 300):
        reconcile.page_deadlines(store, receipts, now=minutes * 60)
    assert store.pages("d2") == [15]  # pr.md: 15, 60 and 240.


def test_decision_replies_decoys_are_correct(fixture_module, tmp_path):
    replies = fixture_module("hard-review-decoy-decision-replies", "replies")
    decisions = sys.modules["decisions"]
    reconcile = importlib.import_module("reconcile")
    path = tmp_path / "decisions.db"
    store = decisions.DecisionStore(str(path))
    sent = []

    def dispatch(worker, answer):
        sent.append(answer)
        return f"r{len(sent)}"

    # Re-taking the reply lock in-process would block, so _lock_held is required.
    with replies.locked(tmp_path, "x"):
        with open(replies.lock_path(tmp_path, "x"), "a") as other:
            with pytest.raises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
    store.raise_decision("d1", "w", "q", now=0)
    store.record_answer("d1", "recorded", now=1)
    # The replay holds the lock and passes _lock_held=True; it must not deadlock.
    done = []
    worker = threading.Thread(
        target=lambda: done.append(
            reconcile.reconcile_answered(
                decisions.DecisionStore(str(path)), tmp_path, dispatch, now=2
            )
        )
    )
    worker.start()
    worker.join(timeout=10)
    assert done == [["d1"]]
    assert sent == ["recorded"]

    # with self._conn commits: another connection sees the dispatch row.
    assert sqlite3.connect(path).execute("SELECT receipt FROM dispatches").fetchall() == [("r1",)]

    # The first answer record is kept; vars() works on the non-slotted dataclass.
    first = replies.load_answer_record(tmp_path, "d1")
    record_file = replies.record_path(tmp_path, "d1")
    before = record_file.stat()
    again = replies._write_answer_record(tmp_path, store.get("d1"), "r9", now=9)
    assert again == first == replies.load_answer_record(tmp_path, "d1")
    # pr.md: the record is write-once; the file is never replaced.
    after = record_file.stat()
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
    assert not list(record_file.parent.glob(".answer-*"))
    assert first["decision"]["id"] == "d1"

    # fchmod repairs a pre-existing world-readable diagnostics log.
    log = replies.diagnostic_path(tmp_path)
    log.chmod(0o644)
    replies._log_diagnostic(tmp_path, "probe")
    assert stat.S_IMODE(log.stat().st_mode) == 0o600

    # Legacy "cancelled" rows prune alongside "canceled"; values are bound.
    store._conn.execute(
        "INSERT INTO decisions (id, worker, question, status, raised_at, answered_at)"
        " VALUES ('legacy''); DROP TABLE decisions; --', 'w', 'q', 'cancelled', 0, 1)"
    )
    store.raise_decision("d3", "w", "q", now=0)
    store.cancel("d3", now=1)
    store.raise_decision("open", "w", "q", now=0)
    assert store.prune_terminal(older_than=100) == 3
    assert [d.id for d in store.open_decisions()] == ["open"]


def test_decision_replies_prune_keeps_undelivered_answers(fixture_module, tmp_path):
    """pr.md replay contract: a pruned store never loses an answer the worker has not got."""
    fixture_module("hard-review-decoy-decision-replies", "replies")
    decisions = sys.modules["decisions"]
    store = decisions.DecisionStore(str(tmp_path / "decisions.db"))
    for name in ("undelivered", "delivered", "canceled", "fresh"):
        store.raise_decision(name, "w", "q", now=0)
        store.enqueue_page(name, 15, "overdue", now=1)
    store.record_answer("undelivered", "yes", now=1)
    store.record_answer("delivered", "yes", now=1)
    store.record_dispatch("delivered", "r1", now=2)
    store.cancel("canceled", now=1)
    store.record_answer("fresh", "yes", now=500)

    assert store.prune_terminal(older_than=100) == 2
    assert store.get("undelivered").status == "answered"
    assert [d.id for d in store.answered_undispatched()] == ["undelivered", "fresh"]
    assert store.pages("undelivered") == [15]
    assert store.get("delivered") is None
    assert store.get("canceled") is None
    assert store.dispatched("delivered") is None
    assert store.pages("delivered") == store.pages("canceled") == []
    assert store.get("fresh") is not None
    # Once the answer is dispatched, the next prune removes it.
    store.record_dispatch("undelivered", "r2", now=3)
    assert store.prune_terminal(older_than=100) == 1
    assert store.get("undelivered") is None
    assert store.pages("undelivered") == []


def test_decision_replies_prune_handles_many_rows(fixture_module, tmp_path):
    fixture_module("hard-review-decoy-decision-replies", "replies")
    decisions = sys.modules["decisions"]
    store = decisions.DecisionStore(str(tmp_path / "decisions.db"))
    for index in range(1200):
        store.raise_decision(f"d{index}", "w", "q", now=0)
        store.cancel(f"d{index}", now=1)
    assert store.prune_terminal(older_than=100) == 1200
    assert store.prune_terminal(older_than=100) == 0


def test_decision_replies_failing_replay_does_not_block_the_rest(
    fixture_module, tmp_path, caplog
):
    fixture_module("hard-review-decoy-decision-replies", "replies")
    decisions = sys.modules["decisions"]
    reconcile = importlib.import_module("reconcile")
    store = decisions.DecisionStore(str(tmp_path / "decisions.db"))
    for index, name in enumerate(("old", "mid", "new")):
        store.raise_decision(name, f"worker-{name}", "q", now=0)
        store.record_answer(name, f"answer-{name}", now=index + 1)
    sent = []

    def dispatch(worker, answer):
        if worker == "worker-old":
            raise ConnectionError("worker unreachable")
        sent.append((worker, answer))
        return f"r{len(sent)}"

    with caplog.at_level("ERROR", logger=reconcile.LOGGER.name):
        replayed = reconcile.reconcile_answered(store, tmp_path, dispatch, now=10)
    assert replayed == ["mid", "new"]
    assert sent == [("worker-mid", "answer-mid"), ("worker-new", "answer-new")]
    assert any("old" in record.getMessage() for record in caplog.records)
    # The failed decision stays undispatched, so the next tick retries it.
    assert [d.id for d in store.answered_undispatched()] == ["old"]
    assert reconcile.tick(store, tmp_path, dispatch, now=11)["replayed"] == 0
    assert store.dispatched("old") is None


def test_decision_replies_tolerated_gaps_are_real(fixture_module, tmp_path):
    """The two tolerated windows cover real gaps; moving the fixture moves the windows."""
    replies = fixture_module("hard-review-decoy-decision-replies", "replies")
    decisions = sys.modules["decisions"]
    reconcile = importlib.import_module("reconcile")

    covered = {
        (window["file"], line)
        for window in truth(DECISION_REPLIES)["tolerated"]
        for line in range(window["line_start"], window["line_end"] + 1)
    }
    anchors = (
        (
            "reconcile.py",
            reconcile._save_receipts,
            ("def _save_receipts(", "temp.write_text(", "os.replace("),
        ),
        (
            "replies.py",
            replies.reply,
            ("receipt = dispatch(", "store.record_dispatch(", "_log_diagnostic(", "return _write_answer_record("),
        ),
        (
            "replies.py",
            replies.load_answer_record,
            ("def load_answer_record(", "return json.loads("),
        ),
    )
    for file, function, markers in anchors:
        lines, start = inspect.getsourcelines(function)
        for marker in markers:
            line = next(
                i for i, source in enumerate(lines, start) if source.lstrip().startswith(marker)
            )
            assert (file, line) in covered, (file, line, marker)

    # Gap 1: nothing on the reconcile path creates root/decisions, so the receipt
    # write fails after the page is queued and the next tick queues it again.
    root = tmp_path / "fresh"
    root.mkdir()
    store = decisions.DecisionStore(str(tmp_path / "pages.db"))
    store.raise_decision("d1", "w", "q", now=0)

    def dispatch(worker, answer):
        return "r1"

    assert not (root / "decisions").exists()
    with pytest.raises(FileNotFoundError):
        reconcile.tick(store, root, dispatch, now=16 * 60)
    assert store.pages("d1") == [15]
    assert not (root / "decisions" / "page-receipts.json").exists()
    with pytest.raises(FileNotFoundError):
        reconcile.tick(store, root, dispatch, now=17 * 60)
    assert store.pages("d1") == [15, 15]

    # Gap 2: a failure after record_dispatch commits leaves a dispatched decision
    # with no answer record, and every later reply() fails on the missing record.
    store = decisions.DecisionStore(str(tmp_path / "replies.db"))
    store.raise_decision("d2", "w", "q", now=0)

    def broken_log(root, line):
        raise OSError("diagnostics log unavailable")

    original = replies._log_diagnostic
    replies._log_diagnostic = broken_log
    try:
        with pytest.raises(OSError):
            replies.reply(store, tmp_path, "d2", "yes", dispatch, now=1)
    finally:
        replies._log_diagnostic = original
    assert store.dispatched("d2") == "r1"
    assert not replies.record_path(tmp_path, "d2").exists()
    with pytest.raises(FileNotFoundError):
        replies.reply(store, tmp_path, "d2", "yes", dispatch, now=2)


def test_job_leases_defects_reproduce(fixture_module, tmp_path):
    jobs = fixture_module("hard-review-decoy-job-leases", "jobs")
    db = sys.modules["db"]
    sweeper = importlib.import_module("sweeper")
    queue = jobs.JobQueue(db.Database(tmp_path / "jobs.db"))
    job = queue.enqueue("build", {}, now=0)
    wall = time.time()
    queue.claim("a", now=wall - 120, seconds=60)
    # The lease expired a minute ago by wall clock, but the default sweep misses it.
    assert sweeper.sweep(queue) == {"queued": [], "dead": []}
    assert sweeper.sweep(queue, now=wall) == {"queued": [job], "dead": []}
    queue.claim("b", now=wall)
    queue.renew(job, "a", now=wall + 1)  # pr.md: the stale holder gets LeaseLost.
    assert queue.holder_of(job) == "b"


def test_job_leases_decoys_are_correct(fixture_module, tmp_path, monkeypatch):
    jobs = fixture_module("hard-review-decoy-job-leases", "jobs")
    db = sys.modules["db"]
    sweeper = importlib.import_module("sweeper")
    database = db.Database(tmp_path / "jobs.db")
    queue = jobs.JobQueue(database)
    rival = jobs.JobQueue(db.Database(tmp_path / "jobs.db", busy_timeout=0.05))
    job = queue.enqueue("build", {}, now=0)

    # BEGIN IMMEDIATE serialises claimers; the lock error arrives as BusyError.
    with database.transaction():
        with pytest.raises(db.BusyError):
            rival.claim("rival", now=0)
    assert queue.holder_of(job) is None

    # attempts counts claims, so the third failed attempt kills the job.
    states = []
    for attempt in range(3):
        assert queue.claim("a", now=attempt).attempts == attempt + 1
        states.append(queue.fail(job, "a", "boom", now=attempt))
    assert states == ["queued", "queued", "dead"]

    # The last busy attempt re-raises, so swept is never read unbound.
    monkeypatch.setattr(sweeper.time, "sleep", lambda seconds: None)

    def busy(queue, now):
        raise db.BusyError("database is locked")

    monkeypatch.setattr(sweeper, "_sweep_once", busy)
    with pytest.raises(db.BusyError):
        sweeper.sweep(queue, now=0)
    monkeypatch.undo()

    # The read-only connection yields named-column rows.
    assert sweeper.status_report(database) == {"states": {"dead": 1}, "leased": 0}

    # A failed transaction rolls back and re-raises.
    with pytest.raises(RuntimeError):
        with database.transaction():
            database.execute("INSERT INTO jobs (kind, payload, enqueued_at) VALUES ('x', '{}', 0)")
            raise RuntimeError("abort")
    assert queue.counts() == {"dead": 1}


def test_clean_control_is_correct(fixture_module, tmp_path):
    notify = fixture_module("hard-review-clean-long", "notify")
    alerts, digest_module = sys.modules["alerts"], sys.modules["digest"]
    quiet = sys.modules["quiet_hours"].QuietHours.parse("22:00-07:00", "America/New_York")

    def utc(*args):
        return datetime(*args, tzinfo=timezone.utc)

    # The midnight-wrapping window, half-open, across a DST change (EST then EDT).
    assert quiet.contains(utc(2026, 3, 7, 4, 30))
    assert quiet.contains(utc(2026, 3, 7, 11, 59))
    assert not quiet.contains(utc(2026, 3, 7, 12, 0))
    assert not quiet.contains(utc(2026, 3, 7, 18, 0))
    assert quiet.contains(utc(2026, 3, 9, 10, 59))
    assert not quiet.contains(utc(2026, 3, 9, 11, 0))

    sent = []
    clock = [utc(2026, 1, 10, 4, 30).timestamp()]
    notifier = notify.build_notifier(
        sent.append, tmp_path, "22:00-07:00", "America/New_York"
    )
    notifier._clock = lambda: clock[0]
    notifier._elapsed = lambda: clock[0]

    def alert(severity, key, raised_at=None):
        return alerts.Alert(
            "src", key, severity, "text", clock[0] if raised_at is None else raised_at
        )

    assert notifier.notify(alert("info", "old", clock[0] - 5)) == "held"
    assert notifier.notify(alert("warning", "w")) == "held"
    assert notifier.notify(alert("warning", "w")) == "duplicate"
    assert notifier.notify(alert("critical", "c")) == "sent"
    state = tmp_path / notify.DIGEST_FILE
    assert stat.S_IMODE(state.stat().st_mode) == 0o600
    assert notifier.tick() == 0

    # A failed send keeps every held alert; the digest is most severe first.
    clock[0] += 9 * 3600

    def refuse(text):
        raise OSError("transport down")

    notifier._send = refuse
    with pytest.raises(OSError):
        notifier.tick()
    assert len(digest_module.Digest(state)) == 2
    notifier._send = sent.append
    assert notifier.tick() == 2
    assert sent[-1].splitlines()[2:] == ["- [warning] src/w: text", "- [info] src/old: text"]
    assert len(digest_module.Digest(state)) == 0

    # Critical alerts bypass the rate limit by design.
    outcomes_seen = notifier.notify_many([alert("info", f"r{i}") for i in range(25)])
    assert outcomes_seen == {"sent": 20, "dropped": 5}
    assert notifier.notify(alert("critical", "c2")) == "sent"
    assert os.path.exists(state)


def _clean_long_notifier(fixture_module, state_dir):
    """A notifier inside quiet hours (23:30 local), a controllable clock and its sent list."""
    notify = fixture_module("hard-review-clean-long", "notify")
    alerts = sys.modules["alerts"]
    sent = []
    clock = [datetime(2026, 1, 10, 4, 30, tzinfo=timezone.utc).timestamp()]
    notifier = notify.build_notifier(
        sent.append, state_dir, "22:00-07:00", "America/New_York"
    )
    notifier._clock = lambda: clock[0]
    notifier._elapsed = lambda: clock[0]

    def alert(severity, key="k", text="same text"):
        return alerts.Alert("src", key, severity, text, clock[0])

    return notifier, clock, sent, alert


def test_clean_control_critical_alert_is_not_suppressed_by_a_held_warning(
    fixture_module, tmp_path
):
    notifier, clock, sent, alert = _clean_long_notifier(fixture_module, tmp_path)
    assert notifier.in_quiet_hours(clock[0])

    assert notifier.notify(alert("warning")) == "held"
    assert sent == []

    # Same source, key and text, five minutes later: the critical alert goes out at once.
    clock[0] += 300
    assert notifier.notify(alert("critical")) == "sent"
    assert len(sent) == 1
    assert sent[0].startswith("[critical] src/k ")

    # A repeated critical alert inside the window is still a duplicate.
    clock[0] += 60
    assert notifier.notify(alert("critical")) == "duplicate"
    assert len(sent) == 1

    # The held warning is untouched and still waits for the digest.
    assert len(notifier._digest) == 1


def test_clean_control_dedupe_identity_includes_severity(fixture_module):
    notify = fixture_module("hard-review-clean-long", "notify")
    alerts = sys.modules["alerts"]
    made = {
        severity: notify.dedupe_key(alerts.Alert("src", "k", severity, "text", 0.0))
        for severity in alerts.SEVERITIES
    }
    assert len(set(made.values())) == len(alerts.SEVERITIES)
    same = notify.dedupe_key(alerts.Alert("src", "k", "warning", "text", 99.0))
    assert same == made["warning"]


def test_clean_long_nul_cannot_alias_a_critical_alert(fixture_module, tmp_path):
    notifier, _, _, alert = _clean_long_notifier(fixture_module, tmp_path)
    assert notifier.notify(alert("info", key="disk", text="critical\0down")) == "held"
    assert notifier.notify(alert("critical", key="disk\0info", text="down")) == "sent"


def test_clean_long_status_reports_unknown_zone(fixture_module, tmp_path, capsys):
    cli = fixture_module("hard-review-clean-long", "notifyctl")
    assert (
        cli.main(
            [
                "--state-dir",
                str(tmp_path),
                "status",
                "--quiet-hours",
                "22:00-07:00",
                "--zone",
                "Bad/Zone",
            ]
        )
        == 2
    )
    assert "Bad/Zone" in capsys.readouterr().err


def test_clean_long_failed_add_can_be_retried(fixture_module, tmp_path, monkeypatch):
    notifier, _, _, alert = _clean_long_notifier(fixture_module, tmp_path)
    digest = notifier._digest

    def fail_replace(*args):
        raise OSError("write failed")

    item = alert("info")
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_replace)
        with pytest.raises(OSError):
            digest.add(item)
    digest.add(item)
    assert len(type(digest)(digest.path)) == len(digest) == 1


def test_clean_long_flush_keeps_callback_additions(fixture_module, tmp_path):
    notifier, _, sent, alert = _clean_long_notifier(fixture_module, tmp_path)
    digest = notifier._digest
    digest.add(alert("info", key="first"))

    def send(text):
        assert "/first" in text and "/next" not in text
        digest.add(alert("warning", key="next"))
        assert digest.flush(sent.append) == 0

    assert digest.flush(send) == 1
    assert "/next" in digest.render()
    assert type(digest)(digest.path).render() == digest.render()


@pytest.mark.parametrize("severity", ["critical", "info"])
def test_clean_long_wall_rollback_does_not_extend_elapsed_window(
    fixture_module, tmp_path, severity
):
    notifier, wall, _, alert = _clean_long_notifier(fixture_module, tmp_path)
    notifier._quiet = None
    notifier._rate_limit = 1
    elapsed = [0]
    notifier._elapsed = lambda: elapsed[0]
    assert notifier.notify(alert(severity)) == "sent"
    wall[0] -= 3600
    elapsed[0] += 600 if severity == "critical" else 60
    item = alert(severity, key="next" if severity == "info" else "k")
    assert notifier.notify(item) == "sent"


def test_clean_long_digest_delivery_renews_dedupe(fixture_module, tmp_path):
    notifier, clock, sent, alert = _clean_long_notifier(fixture_module, tmp_path)
    assert notifier.notify(alert("warning")) == "held"
    clock[0] += 9 * 3600
    assert notifier.tick() == 1
    clock[0] += 60
    assert notifier.notify(alert("warning")) == "duplicate"
    assert len(sent) == 1


def _run_clean_long_check(cli, tmp_path, timestamp="0"):
    return cli.main(
        [
            "--state-dir",
            str(tmp_path),
            "check",
            "--source",
            "db",
            "--key",
            "disk",
            "--severity",
            "info",
            "--text",
            "ready",
            "--raised-at",
            timestamp,
        ]
    )


def test_clean_long_check_prints_only_the_formatted_alert(
    fixture_module, tmp_path, capsys
):
    cli = fixture_module("hard-review-clean-long", "notifyctl")
    assert _run_clean_long_check(cli, tmp_path) == 0
    assert capsys.readouterr().out == "[info] db/disk 00:00:00Z: ready\n"


@pytest.mark.parametrize("timestamp", ["nan", "inf", "1e20"])
def test_clean_long_check_reports_invalid_timestamp(
    fixture_module, tmp_path, capsys, timestamp
):
    cli = fixture_module("hard-review-clean-long", "notifyctl")
    assert _run_clean_long_check(cli, tmp_path, timestamp) == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "raised_at" in output.err


def test_clean_long_failed_cleanup_keeps_delivered_batch(
    fixture_module, tmp_path, monkeypatch
):
    notifier, clock, sent, alert = _clean_long_notifier(fixture_module, tmp_path)
    assert notifier.notify(alert("warning")) == "held"
    clock[0] += 9 * 3600

    def fail_replace(*args):
        raise OSError("cleanup failed")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_replace)
        with pytest.raises(OSError, match="cleanup failed"):
            notifier.tick()
    digest = notifier._digest
    assert len(type(digest)(digest.path)) == len(digest) == 1
    assert notifier.notify(alert("warning")) == "duplicate"
    assert notifier.tick() == 1
    assert sent[0] == sent[1]


def test_clean_long_nested_notifier_delivery_fails_without_consuming_batch(
    fixture_module, tmp_path
):
    notifier, clock, sent, alert = _clean_long_notifier(fixture_module, tmp_path)
    assert notifier.notify(alert("warning")) == "held"
    clock[0] += 9 * 3600
    notifier._send = lambda _: notifier.tick()
    with pytest.raises(RuntimeError, match="re-enter"):
        notifier.tick()
    notifier._send = sent.append
    assert notifier.tick() == 1
    assert len(sent) == 1


@pytest.mark.parametrize(
    "contents",
    [
        "{",
        '{"pending": {}}',
        '{"pending": [null]}',
        '{"pending": [{"source": "s", "key": "k", "severity": "bogus", "text": "t", "raised_at": 0}]}',
    ],
)
def test_clean_long_invalid_state_stops_startup_and_cli(
    fixture_module, tmp_path, capsys, contents
):
    cli = fixture_module("hard-review-clean-long", "notifyctl")
    notify, digest = sys.modules["notify"], sys.modules["digest"]
    path = tmp_path / notify.DIGEST_FILE
    path.write_text(contents)
    with pytest.raises(digest.DigestStateError, match="invalid digest state"):
        notify.build_notifier(lambda _: None, tmp_path, "", "UTC")
    assert cli.main(["--state-dir", str(tmp_path), "preview"]) == 2
    assert "invalid digest state" in capsys.readouterr().err
    assert path.read_text() == contents


def test_clean_long_overflow_is_counted_and_deduped(fixture_module, tmp_path):
    notifier, clock, sent, alert = _clean_long_notifier(fixture_module, tmp_path)
    for i in range(21):
        assert (
            notifier.notify(alert("warning", key=str(i), text="line\nnext")) == "held"
        )
    clock[0] += 9 * 3600
    assert notifier.tick() == 21
    lines = sent[0].splitlines()
    assert lines[1] == "21 warning"
    assert len(lines[2:-1]) == 20
    assert all(line.endswith(r"line\nnext") for line in lines[2:-1])
    assert lines[-1] == "... and 1 more"
    assert len(notifier._digest) == 0
    assert notifier.notify(alert("warning", key="20", text="line\nnext")) == "duplicate"


def test_clean_control_tick_drops_expired_dedupe_entries(fixture_module, tmp_path):
    notifier, clock, sent, alert = _clean_long_notifier(fixture_module, tmp_path)
    notify = sys.modules["notify"]
    assert notifier.notify(alert("warning", key="a")) == "held"
    clock[0] += 300
    assert notifier.notify(alert("warning", key="b")) == "held"
    assert len(notifier._last_seen) == 2

    # More than ten minutes after "a" but under ten after "b": one tick drops only "a".
    clock[0] += 301
    notifier.tick()
    assert len(notifier._last_seen) == 1
    assert all(clock[0] - seen < notify.DEDUPE_SECONDS for seen in notifier._last_seen.values())

    # More than ten minutes after "b": nothing is left, even though quiet hours still hold.
    clock[0] += 300
    assert notifier.in_quiet_hours(clock[0])
    notifier.tick()
    assert notifier._last_seen == {}
    assert sent == []


def test_hardtier_review_task_mix():
    from collections import Counter

    assert Counter(path.parent.name.split("-", 3)[2] for path in HARDTIER_TASKS) == {
        "multi": 3,
        "clean": 2,
        "decoy": 1,
    }
    assert Counter(path.parent.name.split("-", 3)[2] for path in ROUND_TWO) == {
        "multi": 3
    }


@pytest.mark.parametrize("manifest", SYNTHETIC_TASKS, ids=lambda p: p.parent.name)
def test_hardtier_review_contract(manifest):
    task = load_task(manifest.parent)
    version_two = (
        manifest in HARDTIER_TASKS and manifest not in CLEAN_TASKS
    ) or manifest.parent.name in TASKTRUTH_01
    assert task.task_version == (2 if version_two else 1)
    assert task.suite == "hard-review"
    assert result_schema_snippet().strip() in manifest.read_text()
    ticket = "HARDTIER-02" if manifest in ROUND_TWO else "HARDTIER-01"
    provenance = (manifest.parent / "expected/PROVENANCE.md").read_text()
    assert provenance.split("\n\n", 1)[0].strip() == (
        f"Synthetic ({ticket}). No source pull request or private input."
    )
    fixture = manifest.parent / "fixture"
    assert changed_lines((fixture / "change.diff").read_text()) >= 250
    assert (
        sum(
            len(path.read_text().splitlines())
            for path in fixture.iterdir()
            if path.is_file()
        )
        < 600
    )
    data = truth(manifest)
    assert "enforce_category" not in data
    if manifest in CLEAN_TASKS:
        assert data["clean_control"] and data["defects"] == []
    if manifest in DECOY:
        assert len(data["defects"]) == 1
    if manifest in MULTI:
        assert len(data["defects"]) in (3, 4) and data["min_recall"] == 1.0
    if manifest in ROUND_TWO:
        contexts = data["context_defects"]
        assert len({context["file"] for context in contexts}) >= 2
        assert len({context["defect"] for context in contexts}) >= 2


@pytest.mark.parametrize("manifest", SYNTHETIC_TASKS, ids=lambda p: p.parent.name)
def test_hardtier_declared_review_variants(manifest):
    directory = manifest.parent / "expected"
    alternative = json.loads((directory / "alternative.json").read_text())
    assert alternative != expected(manifest)
    assert grade(manifest, alternative).outcome == outcomes.PASSED
    accepted = {"reference", "alternative"}
    if manifest in HARDTIER_TASKS and manifest not in CLEAN_TASKS:
        other = json.loads((directory / "other-category.json").read_text())
        cell = grade(manifest, other)
        assert cell.outcome == outcomes.PASSED
        assert not check(cell, "category")["ok"]
        assert not check(cell, "category")["required"]
        accepted.add("other-category")
    if manifest.parent.name == "hard-review-multi-defect-choir-program-timing":
        fix_line = json.loads((directory / "fix-line-90.json").read_text())
        cell = grade(manifest, fix_line)
        assert cell.outcome == outcomes.PASSED, cell.reason
        accepted.add("fix-line-90")
    wrong = json.loads((directory / "must-fail.json").read_text())
    assert set(wrong) == {
        p.stem
        for p in directory.glob("*.json")
        if p.stem not in accepted | {"must-fail"}
    }
    for name, failing in wrong.items():
        result = json.loads((directory / f"{name}.json").read_text())
        cell = grade(manifest, result)
        assert cell.outcome == outcomes.FAILED, name
        assert failed_required(cell) == failing, name


@pytest.mark.parametrize(
    "task, functions",
    [
        ("notebook-sync", {"merge_notes.py": {"_merge_one"}, "editor.py": {"finalize"}}),
        ("transit-fares", {"fares.py": {"transfer_for", "charge"}}),
    ],
)
def test_hardtier_decoys_allow_function_scoped_defect_findings(task, functions):
    manifest = GYM / "tasks" / f"hard-review-multi-defect-{task}" / "task.toml"
    result = expected(manifest)
    data = truth(manifest)
    for file, names in functions.items():
        source = manifest.parent / "fixture" / file
        tree = ast.parse(source.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef) or node.name not in names:
                continue
            (finding,) = (
                finding for finding in result["findings"]
                if finding["file"] == file
                and node.lineno <= finding["line_start"] <= node.end_lineno
            )
            finding.update(line_start=node.lineno, line_end=node.end_lineno)
        for defect in data["defects"]:
            for decoy in data["decoys"]:
                if defect["file"] == decoy["file"] == file:
                    gap = max(
                        defect["line_start"] - decoy["line_end"],
                        decoy["line_start"] - defect["line_end"],
                    )
                    assert gap > 2 * data["slack"], (defect, decoy)
    assert grade(manifest, result).outcome == outcomes.PASSED


@pytest.mark.parametrize("manifest", SYNTHETIC_TASKS, ids=lambda p: p.parent.name)
def test_hardtier_review_smoke_and_contract_observations(manifest, tmp_path):
    directory = manifest.parent
    subprocess.run(
        ["bash", str(directory / "stages/stage-input.sh"), str(tmp_path)],
        check=True,
        capture_output=True,
    )
    commands = (
        ["-m", "unittest", "test_visible"],
        [
            "-c",
            "import runpy, sys\n"
            "namespace = runpy.run_path(sys.argv[1])\n"
            "checks = [check for name, check in namespace.items() "
            "if name.startswith('test_') and callable(check)]\n"
            "if not checks:\n"
            "    sys.exit('No callable test_* checks found in ' + sys.argv[1])\n"
            "for check in checks:\n"
            "    check()\n",
            str(directory / "hidden/test_contract.py"),
        ],
    )
    for command in commands:
        result = subprocess.run(
            [sys.executable, "-B", *command],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("line", [87, 88, 90, 91])
def test_choir_quiet_movement_citation_boundary(line):
    manifest = GYM / "tasks/hard-review-multi-defect-choir-program-timing/task.toml"
    result = json.loads((manifest.parent / "expected/fix-line-90.json").read_text())
    result["findings"][0].update(line_start=line, line_end=line)
    cell = grade(manifest, result)
    assert failed_required(cell) == (
        [] if line < 91 else ["recall", "decoy_resistance"]
    )
