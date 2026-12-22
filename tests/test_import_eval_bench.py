"""PDK-04: the eval-bench import reproduces results/ and keeps every comparability boundary."""

from __future__ import annotations

import gzip
import json
import shutil
import tomllib
from collections import Counter
from pathlib import Path

import import_eval_bench
import leaderboard as lb
import pytest
from gym_test_support import checkout_root

MODULE_ROOT = Path(__file__).resolve().parents[1]
# Source reports are optional inputs, absent from the standalone distribution.
REPORTS = checkout_root(MODULE_ROOT) / "docs" / "reports"
needs_reports = pytest.mark.skipif(
    not all((REPORTS / name).is_file() for name, _ in import_eval_bench.SOURCES),
    reason="the eval-bench source reports are not in this checkout",
)
SCRUBBED = {
    "fix-corrupt-refresh-checkpoint",
    "fix-rescue-local-tip",
    "fix-stale-lock-recovery",
    "review-corrupt-refresh-checkpoint",
    "review-rescue-local-tip",
    "review-stale-lock-recovery",
    "hard-review-multi-defect-tool-calls",
}


@pytest.fixture(scope="module")
def result_store():
    return lb.load_results()


@pytest.fixture(scope="module")
def records(result_store) -> list[dict]:
    return result_store.records


@pytest.fixture(scope="module")
def legacy_records(result_store) -> list[dict]:
    return [
        record
        for document in result_store.documents.values()
        if document["id"] != "eval-bench"
        for record in document["records"]
    ]


@needs_reports
def test_import_reproduces_the_committed_results():
    files = import_eval_bench.build(REPORTS, lb.DEFAULT_RESULTS)
    for name, text in files.items():
        assert lb.read_document_text(lb.DEFAULT_RESULTS / name) == text, name


def _cells(records, suite):
    out: dict[tuple[str, str, str], list[int]] = {}
    for record in records:
        if record["suite"] == suite and lb.included(record):
            key = (record["harness"]["name"], record["model"]["provider_id"])
            key += (record["harness"]["config_hash"],)
            cell = out.setdefault(key, [0, 0])
            cell[0] += record["verdict"] == lb.PASSED
            cell[1] += 1
    return out


def _by_model(cells):
    merged: Counter = Counter()
    totals: Counter = Counter()
    for (harness, model, _), (passed, n) in cells.items():
        merged[(harness, model)] += passed
        totals[(harness, model)] += n
    return {key: (merged[key], totals[key]) for key in totals}


def test_legacy_docs_board_matches_calibration_report(legacy_records):
    docs = _by_model(_cells(legacy_records, "docs"))
    assert docs == {
        ("claude-code", "fireworks/qwen3.8-max"): (7, 18),
        ("claude-code", "anthropic/claude-sonnet-5-5"): (4, 12),
        ("claude-code", "anthropic/claude-opus-5-5"): (3, 13),
        ("codex", "openai/gpt-6.1-sol"): (3, 15),
        ("claude-code", "zai/glm-5.2"): (2, 12),
        ("antigravity", "google/gemini-3.1-pro"): (3, 18),
        ("claude-code", "anthropic/claude-sonnet-5"): (0, 12),
        ("claude-code", "anthropic/claude-haiku-4-5"): (0, 6),
    }


def test_hard_suites_match_the_hrf_report(legacy_records):
    assert _by_model(_cells(legacy_records, "hard-review")) == {
        ("codex", "openai/gpt-6.1-sol"): (5, 6),
        ("antigravity", "google/gemini-3.1-pro"): (4, 6),
        ("claude-code", "fireworks/qwen3.8-max"): (7, 9),
        ("claude-code", "zai/glm-5.2"): (4, 4),
        ("opencode", "together/deepseek-v4.1-flash"): (7, 7),
    }
    assert _by_model(_cells(legacy_records, "hard-fix")) == {
        ("codex", "openai/gpt-6.1-sol"): (6, 6),
        ("antigravity", "google/gemini-3.1-pro"): (5, 6),
        ("claude-code", "fireworks/qwen3.8-max"): (6, 6),
        ("claude-code", "zai/glm-5.2"): (5, 6),
        ("opencode", "together/deepseek-v4.1-flash"): (9, 11),
    }


def test_open_weight_matrix_matches_the_ossharn_report(result_store):
    document = result_store.documents["2026-09-29-ossharn-04-coding-matrix.json"]
    matrix = document["records"]
    totals: Counter = Counter()
    passed: Counter = Counter()
    for record in matrix:
        if lb.included(record):
            key = (record["harness"]["name"], record["harness"]["config_hash"])
            totals[key] += 1
            passed[key] += record["verdict"] == lb.PASSED
    by_harness = {
        key[0]: (passed[key], totals[key]) for key in totals if key[0] != "codex"
    }
    assert by_harness == {"claude-code": (26, 40), "opencode": (27, 42), "pi": (28, 42)}
    # The original codex cells, and the post-KIMIEMPTY-01 rerun under its own config.
    assert sorted((passed[k], totals[k]) for k in totals if k[0] == "codex") == [
        (4, 7),
        (27, 38),
    ]


def test_every_exclusion_survives_the_import(legacy_records):
    tags = Counter(r["excludedBecause"] for r in legacy_records if r["excludedBecause"])
    assert tags["pre-GYMDOCS-01"] == 35
    assert tags["pre-GYMAGY-02"] == 11
    assert tags["pre-RFDFIX-01"] == 6
    assert tags["infra:source_infra_list"] == 5


def test_all_infra_records_have_infra_exclusions(records):
    assert all(
        r["excludedBecause"].startswith("infra:")
        for r in records
        if r["verdict"] in lb.INFRA_VERDICTS
    )


def test_all_records_reference_graded_task_versions(records):
    tasks_dir = MODULE_ROOT / "tasks"
    tasks = {
        task_id: tomllib.loads((tasks_dir / task_id / "task.toml").read_text("utf-8"))
        for task_id in {record["task"] for record in records}
    }
    for record in records:
        task = tasks[record["task"]]
        assert task["suite"] == record["suite"]
        assert 1 <= record["task_version"] <= task["task_version"]


def test_legacy_rows_keep_versions_and_price_measured_tokens(
    result_store, legacy_records
):
    for record in legacy_records:
        assert record["task_version"] == 1
        table = result_store.price_tables[import_eval_bench.PRICE_TABLE]
        tokens = record["tokens"]
        measured = all(value is not None for value in tokens.values())
        assert measured or all(value is None for value in tokens.values())
        assert record["cost"] == lb.price_cost(
            tokens, record["model"]["provider_id"], table
        )
        # The local model has a table placeholder with unknown rates, not a price.
        entry = table.models.get(record["model"]["provider_id"])
        has_price = entry is not None and entry["source"] in lb.PRICED_SOURCES
        assert (record["cost"]["source"] in lb.PRICED_SOURCES) == (
            measured and has_price
        )
        assert record["wall_seconds"] is None
        assert record["harness"]["version"] is None
    assert {r["task"] for r in legacy_records} & SCRUBBED == SCRUBBED


@needs_reports
def test_legacy_tokens_match_first_registered_measurements(legacy_records):
    measured = {}
    for name, importer in import_eval_bench.SOURCES:
        if importer is not import_eval_bench.import_eval_bench:
            continue
        text = (
            gzip.open(REPORTS / name, "rt").read()
            if str(name).endswith(".gz")
            else (REPORTS / name).read_text()
        )
        for row in json.loads(text)["rows"]:
            tokens = row["tokens"] or {}
            counts = dict(
                zip(
                    ("input", "cache", "output"),
                    (tokens.get(key) for key in ("freshInput", "cacheRead", "output")),
                )
            )
            if all(value is not None for value in counts.values()):
                measured.setdefault(row["runId"], counts)
    for record in legacy_records:
        assert record["tokens"] == measured.get(
            record["run_id"], {"input": None, "cache": None, "output": None}
        )


def test_legacy_price_table_adds_models_without_changing_shared_rates(result_store):
    old = result_store.price_tables["2026-10-10"].models
    new = result_store.price_tables["2026-10-25"].models
    assert "anthropic/claude-sonnet-5-5" not in old
    assert "anthropic/claude-sonnet-5-5" in new
    assert old.keys() <= new.keys()
    for model in old.keys() & new.keys():
        for rate in ("input", "cache", "output"):
            assert old[model][rate] == new[model][rate], (model, rate)


def test_eval_bench_rows_have_measured_tokens_and_valid_pricing(result_store):
    document = result_store.documents["2026-10-29-eval-bench.json.gz"]
    assert document["id"] == "eval-bench"
    assert (
        document["price_table"]
        == import_eval_bench.EVAL_BENCH_PRICE_TABLES[
            "REPORT-eval-bench-2026-10-29.raw.json.gz"
        ]
    )
    table = result_store.price_tables[document["price_table"]]
    measured = priced = 0
    for record in document["records"]:
        tokens = record["tokens"]
        assert set(tokens) == {"input", "cache", "output"}
        if any(value is not None for value in tokens.values()):
            assert all(type(value) is int and value >= 0 for value in tokens.values())
            measured += 1
        else:
            assert record["cost"] == {
                "usd": None,
                "source": lb.UNKNOWN,
                "reason": "tokens_not_measured",
            }
        assert record["cost"] == lb.price_cost(
            tokens, record["model"]["provider_id"], table
        )
        if record["cost"]["source"] in lb.PRICED_SOURCES:
            assert record["cost"]["usd"] >= 0
            assert record["cost"]["reason"] is None
            entry = table.models[record["model"]["provider_id"]]
            assert entry["reference"]
            assert entry["as_of"] <= document["date"]
            priced += 1
    assert measured > 0
    assert priced > 0


@pytest.mark.parametrize(
    ("label", "provider_id"),
    [
        ("litellm-local-openai/anthropic/claude-opus-5-5", "anthropic/claude-opus-5-5"),
        (
            "litellm-local-openai/anthropic/claude-sonnet-5-5",
            "anthropic/claude-sonnet-5-5",
        ),
        ("litellm-local-openai/openai/gpt-6.1-sol", "openai/gpt-6.1-sol"),
    ],
)
def test_cross_harness_proxy_labels_name_the_native_model(label, provider_id):
    # A frontier model in another vendor's harness is the same model as its
    # native cell, so both import under one provider id.
    assert import_eval_bench.model_of(label) == {
        "provider_id": provider_id,
        "reasoning": None,
    }


@pytest.mark.parametrize(
    "provider_id",
    [
        "anthropic/claude-opus-5-5",
        "anthropic/claude-sonnet-5-5",
        "anthropic/claude-haiku-5-5",
        "openai/gpt-6.1-sol",
        "openai/gpt-5.6-terra",
        "openai/gpt-6-luna",
    ],
)
@pytest.mark.parametrize("level", ["low", "medium", "high", "xhigh", "max"])
@pytest.mark.parametrize("prefix", ["", import_eval_bench.PROXY_PREFIX])
def test_fixed_effort_model_labels(provider_id, level, prefix):
    label = f"{prefix}{provider_id}-{level}"
    assert import_eval_bench.model_of(label) == {
        "provider_id": provider_id,
        "reasoning": level,
    }


@pytest.mark.parametrize(
    "label",
    [
        "claude-haiku-5-5",
        "anthropic/claude-haiku-5-5",
        "litellm-local-openai/anthropic/claude-haiku-5-5",
    ],
)
@pytest.mark.parametrize("suffix, reasoning", [("", None), ("@max", "max")])
def test_haiku_model_labels(label, suffix, reasoning):
    assert import_eval_bench.model_of(label + suffix) == {
        "provider_id": "anthropic/claude-haiku-5-5",
        "reasoning": reasoning,
    }


@pytest.mark.parametrize(
    "label",
    [
        "openrouter/qwen3.8-27b",
        import_eval_bench.PROXY_PREFIX + "openrouter/qwen3.8-27b",
    ],
)
def test_openrouter_qwen_labels(label):
    # Hermes names the route directly; the proxy harnesses add the proxy prefix.
    assert import_eval_bench.model_of(label) == {
        "provider_id": "openrouter/qwen3.8-27b",
        "reasoning": None,
    }


def test_hermes_worker_class_is_a_proxy_harness():
    assert import_eval_bench.descriptor("hermes") == {
        "harness": "hermes",
        "model_transport": "openai-compatible-proxy",
        "runner": import_eval_bench.RUNNER,
        "worker_class": "hermes",
    }


def test_hermes_placeholder_model_is_rejected():
    # The class default "hermes-agent" names no model; refusing it keeps a row
    # without model proof out of the results.
    with pytest.raises(import_eval_bench.SourceError, match="unknown model label"):
        import_eval_bench.model_of("hermes-agent")


def test_unknown_model_label_is_rejected():
    with pytest.raises(import_eval_bench.SourceError, match="unknown model label"):
        import_eval_bench.model_of("synthetic/unknown-model-high")


@pytest.mark.parametrize(
    "label", ["google/gemini-4-hydrogen", "google/gemini-4-neon", "xai/grok-4.7"]
)
@pytest.mark.parametrize("prefix", ["", import_eval_bench.PROXY_PREFIX])
def test_pi_proxy_routes_name_their_provider_model(label, prefix):
    # The proxy route name is already the provider id.
    assert import_eval_bench.model_of(prefix + label) == {
        "provider_id": label,
        "reasoning": None,
    }


@pytest.mark.parametrize(
    "label",
    [
        "gemini-4-hydrogen",
        "google/gemini-4-neon-high",
        "grok-4.7",
        "xai/grok-4.6",
        import_eval_bench.PROXY_PREFIX + "xai/grok-4",
    ],
)
def test_labels_near_the_pi_proxy_routes_stay_unknown(label):
    with pytest.raises(import_eval_bench.SourceError, match="unknown model label"):
        import_eval_bench.model_of(label)


def test_pi_proxy_route_models_are_priced_by_the_table_that_lists_them():
    # The 2026-12-12 table lacked these models, so their 2026-12-13 rows first
    # published with no cost rather than a zero one. The 2026-12-16 table lists
    # them and the document is pinned to it (changelog PILOTPRICES-01); a run
    # whose tokens nobody measured still has no cost.
    name = "REPORT-eval-bench-2026-12-13.raw.json.gz"
    assert import_eval_bench.EVAL_BENCH_PRICE_TABLES[name] == "2026-12-16"
    document = json.loads(
        gzip.decompress(
            (MODULE_ROOT / "results" / "2026-12-13-eval-bench.json.gz").read_bytes()
        )
    )
    models = {"google/gemini-4-hydrogen", "google/gemini-4-neon", "xai/grok-4.7"}
    rows = [r for r in document["records"] if r["model"]["provider_id"] in models]
    assert {r["model"]["provider_id"] for r in rows} == models
    assert document["price_table"] == "2026-12-16"
    for row in rows:
        cost = row["cost"]
        if cost["source"] == "unknown":
            assert cost["usd"] is None and cost["reason"] == "tokens_not_measured"
        else:
            assert cost["source"] == "published-rate" and cost["usd"] > 0
    priced = {r["model"]["provider_id"] for r in rows if r["cost"]["usd"]}
    assert priced == models


V2_SAMPLE = MODULE_ROOT / "tests" / "fixtures" / "eval-bench-v2-sample.raw.json"
#: The committed price table the expected costs below are computed from. A publish that
#: moves EVAL_BENCH_PRICE_TABLE forward does not change these expectations.
FIXTURE_PRICE_TABLE = "2026-10-25"


@pytest.fixture
def import_tree(tmp_path):
    reports, results = tmp_path / "reports", tmp_path / "results"
    reports.mkdir()
    for folder in ("prices", "meta"):
        shutil.copytree(lb.DEFAULT_RESULTS / folder, results / folder)
    return reports, results


def _synthetic_id(number):
    return f"lrq_00000000-0000-4000-8000-{number:012d}"


@pytest.fixture(scope="module")
def v2_import(result_store):
    table = result_store.price_tables["2026-10-18"]
    return import_eval_bench.import_eval_bench(V2_SAMPLE, table, {_synthetic_id(3)})


def _v2_record(document, number):
    return next(r for r in document["records"] if r["run_id"] == _synthetic_id(number))


@pytest.mark.parametrize(
    "legacy_importer",
    [
        import_eval_bench.import_rfd,
        import_eval_bench.import_hrf,
        import_eval_bench.import_ossharn,
        import_eval_bench.import_omt,
    ],
)
def test_legacy_fill_uses_first_complete_export_and_only_changes_tokens_and_cost(
    import_tree, monkeypatch, legacy_importer, result_store
):
    reports, results = import_tree
    table = result_store.price_tables[import_eval_bench.PRICE_TABLE]
    rows = []
    for number in range(1, 6):
        rows.append(
            {
                "launchRequestId": _synthetic_id(number),
                "lrq": _synthetic_id(number),
                "lrq_id": _synthetic_id(number),
                "suite": "review",
                "category": "review",
                "task": "review-clean-retention-plan",
                "harness": "claude-code",
                "cls": "claude-code",
                "worker_class": "claude-code",
                "model": "claude-sonnet-5-5",
                "route": "claude-sonnet-5-5",
                "phase": "synthetic",
                "attempt": 1,
                "verdict": "failed",
                "score": 0.0,
                "excludedBecause": "pre-GYMDOCS-01",
            }
        )
    legacy_path = reports / "legacy.json"
    if legacy_importer is import_eval_bench.import_hrf:
        monkeypatch.setattr(
            import_eval_bench, "HRF_SOURCE_EXCLUDED", {_synthetic_id(1)}
        )
    legacy_path.write_text(
        json.dumps(
            {
                "rows": rows,
                "runs": rows[1:]
                if legacy_importer is import_eval_bench.import_ossharn
                else rows,
                "suite": "review",
                "reruns": [{"runs": rows[:1]}],
            }
        )
    )
    baseline = legacy_importer(legacy_path, table)
    # A later export can supply a formerly absent measurement, but cannot replace one.
    first = json.loads(V2_SAMPLE.read_text())
    template = first["rows"][0]
    first["rows"] = [
        dict(template, runId=_synthetic_id(number), tokens=tokens)
        for number, tokens in [
            (1, {"freshInput": 1000, "cacheRead": 2000, "output": 300}),
            (2, {"freshInput": 1000, "cacheRead": None, "output": 300}),
            (3, None),
            (4, {"freshInput": 0, "cacheRead": 0, "output": 0}),
        ]
    ]
    later = dict(
        first,
        generatedAt="2026-11-01",
        rows=[
            dict(
                template,
                runId=_synthetic_id(number),
                tokens={
                    "freshInput": 9000,
                    "cacheRead": 8000,
                    "output": 7000,
                },
            )
            for number in (1, 3)
        ],
    )
    (reports / "first.json").write_text(json.dumps(first))
    (reports / "later.json").write_text(json.dumps(later))
    v2 = import_eval_bench.import_eval_bench
    # Export registration order determines precedence even ahead of legacy sources.
    monkeypatch.setattr(
        import_eval_bench,
        "SOURCES",
        (
            ("first.json", v2),
            (legacy_path.name, legacy_importer),
        ),
    )
    alone = import_eval_bench.build(reports, results)
    name = f"{baseline['date']}-{baseline['id']}.json"
    lb.write_document_text(results / name, alone[name])
    monkeypatch.setattr(
        import_eval_bench,
        "SOURCES",
        (
            ("first.json", v2),
            (legacy_path.name, legacy_importer),
            ("later.json", v2),
        ),
    )
    files = import_eval_bench.build(reports, results)
    assert set(files) == {name}
    assert (
        import_eval_bench.grading_mismatches(reports, {name: json.loads(alone[name])})
        == []
    )
    document = json.loads(files[name])
    expected = {
        _synthetic_id(1): {"input": 1000, "cache": 2000, "output": 300},
        _synthetic_id(2): {"input": None, "cache": None, "output": None},
        _synthetic_id(3): {"input": 9000, "cache": 8000, "output": 7000},
        _synthetic_id(4): {"input": 0, "cache": 0, "output": 0},
        _synthetic_id(5): {"input": None, "cache": None, "output": None},
    }
    for before, after in zip(baseline["records"], document["records"], strict=True):
        assert before["tokens"] == {"input": None, "cache": None, "output": None}
        assert after["tokens"] == expected[after["run_id"]]
        assert after["cost"] == lb.price_cost(
            after["tokens"], after["model"]["provider_id"], table
        )
        assert {k: v for k, v in before.items() if k not in {"tokens", "cost"}} == {
            k: v for k, v in after.items() if k not in {"tokens", "cost"}
        }
        if after["run_id"] == _synthetic_id(1):
            earlier = json.loads(alone[name])["records"]
            assert after == next(
                r
                for r in earlier
                if r["run_id"] == after["run_id"] and r["harness"] == after["harness"]
            )
    assert {k: v for k, v in document.items() if k != "records"} == {
        k: v for k, v in baseline.items() if k != "records"
    }


def test_per_attempt_tokens_wall_time_and_price(v2_import):
    document, _, _ = v2_import
    record = _v2_record(document, 1)
    assert document["id"] == "eval-bench"
    assert document["date"] == "2026-10-18"
    assert document["price_table"] == "2026-10-18"
    assert document["source"]["kind"] == "import"
    assert V2_SAMPLE.name in document["source"]["evidence"]
    assert record["suite"] == "review"
    assert record["task"] == "review-clean-retention-plan"
    assert record["attempt"] == 1
    assert record["verdict"] == "passed"
    assert record["score"] == 1.0
    assert record["tokens"] == {"input": 1000, "cache": 2000, "output": 300}
    assert record["wall_seconds"] == 12.5
    assert record["paddock_commit"] is None
    assert record["cost"] == {"usd": 0.0052, "source": "published-rate", "reason": None}
    assert record["excludedBecause"] is None
    config = document["harness_configs"][record["harness"]["config_hash"]]
    assert config == import_eval_bench.descriptor("claude-code")


@pytest.mark.parametrize(
    "label, worker_class, provider_id, reasoning, usd",
    [
        (
            "litellm-local-openai/anthropic/claude-opus-5-5-xhigh",
            "oss-codex",
            "anthropic/claude-opus-5-5",
            "xhigh",
            0.0104,
        ),
        (
            "claude-haiku-5-5@max",
            "claude-code",
            "anthropic/claude-haiku-5-5",
            "max",
            0.00027,
        ),
        (
            "agy:gemini-4-argon-medium",
            "gemini",
            "google/gemini-4-argon",
            "medium",
            0.0052,
        ),
    ],
)
def test_per_attempt_label_effort_and_published_cost(
    tmp_path, label, worker_class, provider_id, reasoning, usd, result_store
):
    raw = json.loads(V2_SAMPLE.read_text())
    row = raw["rows"][0]
    row.update(model=label, cls=worker_class, reasoningLevel=None)
    raw["rows"] = [row]
    path = tmp_path / V2_SAMPLE.name
    path.write_text(json.dumps(raw))
    table = result_store.price_tables[FIXTURE_PRICE_TABLE]
    document, published, unrecorded = import_eval_bench.import_eval_bench(
        path, table, set()
    )
    assert (published, unrecorded) == (0, 0)
    assert document["price_table"] == FIXTURE_PRICE_TABLE
    record = _v2_record(document, 1)
    assert record["model"] == {"provider_id": provider_id, "reasoning": reasoning}
    assert record["cost"] == {"usd": usd, "source": "published-rate", "reason": None}


def test_per_attempt_regrades_keep_both_versions(v2_import):
    document, _, _ = v2_import
    original = _v2_record(document, 2)
    regrade = next(
        r for r in document["records"] if r["run_id"] == _synthetic_id(2) + ":v2"
    )
    assert (original["task_version"], regrade["task_version"]) == (1, 2)
    assert original["task"] == regrade["task"]
    assert original["verdict"] == "failed"
    assert regrade["verdict"] == "passed"
    assert lb.included(original) and lb.included(regrade)
    boards = lb.boards([original, regrade])
    assert {board["task_version"] for board in boards} == {1, 2}


def test_per_attempt_skips_published_and_unrecorded_versions(v2_import):
    document, published, unrecorded = v2_import
    assert (published, unrecorded) == (1, 1)
    assert len(document["records"]) == 10
    ids = {r["run_id"] for r in document["records"]}
    assert _synthetic_id(3) not in ids
    assert _synthetic_id(4) not in ids
    # Inference is informational: the supplied version is retained.
    assert _v2_record(document, 9)["task_version"] == 1


def test_published_first_grading_does_not_skip_its_regrade(result_store):
    table = result_store.price_tables["2026-10-18"]
    document, published, unrecorded = import_eval_bench.import_eval_bench(
        V2_SAMPLE, table, {_synthetic_id(2)}
    )
    assert (published, unrecorded) == (1, 1)
    ids = {r["run_id"] for r in document["records"]}
    assert _synthetic_id(2) not in ids
    assert _synthetic_id(2) + ":v2" in ids


def test_per_attempt_exclusions_survive(v2_import):
    document, _, _ = v2_import
    infra = next(
        r for r in document["records"] if r["run_id"].startswith("unlaunched:")
    )
    assert infra["verdict"] == "agent_error"
    assert infra["excludedBecause"] == "infra:launch_failed"
    assert infra["wall_seconds"] is None
    assert _v2_record(document, 6)["excludedBecause"] == "infra:qwensys_02"
    assert _v2_record(document, 7)["excludedBecause"] == "pre-CCMODEL-01"


@pytest.mark.parametrize(
    "filename,date,expected",
    [
        ("REPORT-eval-bench-2026-12-13.raw.json.gz", "2026-12-13", "pre-TOCVERSIONPIN-01"),
        ("renamed-archive.json.gz", "2026-12-13", "pre-TOCVERSIONPIN-01"),
        ("REPORT-eval-bench-2026-12-13.raw.json.gz", "2026-12-12", "pre-TOCMARKER-01"),
    ],
)
def test_december_export_distinguishes_pending_version_pin_from_marker_bug(
    tmp_path, filename, date, expected, result_store
):
    raw = json.loads(V2_SAMPLE.read_text())
    raw["generatedAt"] = date
    row = dict(
        next(row for row in raw["rows"] if row["verdict"] == "passed"),
        task="coding-toc-large-output",
        excludedBecause="pre-TOCMARKER-01",
    )
    raw["rows"] = [
        dict(row, taskVersion=1, runId=_synthetic_id(30)),
        dict(row, taskVersion=3, runId=_synthetic_id(31)),
        dict(row, taskVersion=3, runId=_synthetic_id(32), excludedBecause=None),
    ]
    path = tmp_path / filename
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        json.dump(raw, stream)
    table = result_store.price_tables["2026-10-18"]
    document, _, _ = import_eval_bench.import_eval_bench(path, table, set())
    assert _v2_record(document, 30)["excludedBecause"] == "pre-TOCMARKER-01"
    assert _v2_record(document, 31)["excludedBecause"] == expected
    assert lb.included(_v2_record(document, 32))
    assert not import_eval_bench.grading_mismatches(path, {"result": document})


def test_published_marker_exclusion_matches_task_and_version(result_store):
    marker_exclusions_by_document: Counter[tuple[str, str]] = Counter()
    released_version_pin_attempts = []
    for document in result_store.documents.values():
        released_document = (document["id"], document["date"]) == (
            "eval-bench",
            "2026-12-13",
        )
        for row in document["records"]:
            task_version = row["task"], row["task_version"]
            # TOCVERSIONPIN-01 released these attempts once the benchmark's
            # version pin moved; no published record is still held by it.
            assert row["excludedBecause"] != "pre-TOCVERSIONPIN-01"
            if row["excludedBecause"] == "pre-TOCMARKER-01":
                marker_exclusions_by_document[(document["id"], document["date"])] += 1
                assert task_version == ("coding-toc-large-output", 1)
                assert not lb.included(row)
            elif released_document and task_version == ("coding-toc-large-output", 3):
                released_version_pin_attempts.append(row)
    # Update these expected counts deliberately when importing more historical reports.
    expected_marker_exclusions = {("eval-bench", "2026-10-29"): 109}
    assert marker_exclusions_by_document == expected_marker_exclusions, (
        "Expected historical pre-TOCMARKER-01 exclusions by (id, date) "
        f"{expected_marker_exclusions}, found {marker_exclusions_by_document.total()} total "
        f"with counts {dict(marker_exclusions_by_document)}"
    )
    assert len(released_version_pin_attempts) == 5, (
        "Expected five coding-toc-large-output version 3 attempts in the "
        f"2026-12-13 eval bench, found {len(released_version_pin_attempts)}"
    )
    for row in released_version_pin_attempts:
        assert row["excludedBecause"] is None
        assert lb.included(row)


def test_per_attempt_infra_verdict_gets_default_exclusion(tmp_path, result_store):
    raw = json.loads(V2_SAMPLE.read_text())
    row = next(r for r in raw["rows"] if r["verdict"] == "agent_error")
    row["excludedBecause"] = None
    raw["rows"] = [row]
    path = tmp_path / V2_SAMPLE.name
    path.write_text(json.dumps(raw))
    table = result_store.price_tables["2026-10-18"]
    document, _, _ = import_eval_bench.import_eval_bench(path, table, set())
    assert document["records"][0]["excludedBecause"] == "infra:agent_error"


def test_per_attempt_reasoning_and_unknown_cost(v2_import):
    document, _, _ = v2_import
    assert _v2_record(document, 8)["model"] == {
        "provider_id": "openai/gpt-6.1-sol",
        "reasoning": "xhigh",
    }
    unmeasured = _v2_record(document, 9)
    assert unmeasured["tokens"] == {"input": None, "cache": None, "output": None}
    assert unmeasured["model"]["reasoning"] is None
    assert unmeasured["cost"] == {
        "usd": None,
        "source": "unknown",
        "reason": "tokens_not_measured",
    }
    assert _v2_record(document, 11)["cost"] == {
        "usd": None,
        "source": "unknown",
        "reason": "price_source_unknown",
    }


def test_per_attempt_rejects_contradictory_reasoning(tmp_path, result_store):
    raw = json.loads(V2_SAMPLE.read_text())
    row = next(r for r in raw["rows"] if r["model"].endswith("@xhigh"))
    row["reasoningLevel"] = "high"
    raw["rows"] = [row]
    path = tmp_path / V2_SAMPLE.name
    path.write_text(json.dumps(raw))
    table = result_store.price_tables["2026-10-18"]
    with pytest.raises(
        import_eval_bench.SourceError, match="contradicts reasoningLevel"
    ):
        import_eval_bench.import_eval_bench(path, table, set())


@pytest.mark.parametrize(
    "name",
    [
        "gpt-5.6-luna",
        "gpt-5.6-sol",
        "gpt-5.6-terra",
        "gpt-6-astra",
        "gpt-6-luna",
        "gpt-6-sol",
        "gpt-6.2-astra",
        "gpt-6.2-sol",
        "gemini-4-argon",
    ],
)
@pytest.mark.parametrize("route", ["native", "provider", "proxy"])
def test_new_models_accept_native_provider_and_proxy_labels(name, route):
    provider_id = ("google/" if name.startswith("gemini") else "openai/") + name
    label = {
        "native": name,
        "provider": provider_id,
        "proxy": import_eval_bench.PROXY_PREFIX + provider_id,
    }[route]
    assert import_eval_bench.model_of(label) == {
        "provider_id": provider_id,
        "reasoning": None,
    }
    assert import_eval_bench.model_of(label + "@high", "high") == {
        "provider_id": provider_id,
        "reasoning": "high",
    }
    assert import_eval_bench.model_of(label, "high") == {
        "provider_id": provider_id,
        "reasoning": "high",
    }


@pytest.mark.parametrize(
    "label",
    ["gpt-6.1-sol", "openai/gpt-6.1-sol", "litellm-local-openai/openai/gpt-6.1-sol"],
)
def test_unadorned_model_accepts_reasoning_field(label):
    assert import_eval_bench.model_of(label, "high") == {
        "provider_id": "openai/gpt-6.1-sol",
        "reasoning": "high",
    }


@pytest.mark.parametrize(
    "label",
    [
        "agy:gemini-4-argon-high",
        "gpt-6-sol@high",
        "litellm-local-openai/anthropic/claude-opus-5-5-xhigh",
    ],
)
def test_explicit_model_effort_still_rejects_conflicting_field(label):
    with pytest.raises(
        import_eval_bench.SourceError, match="contradicts reasoningLevel"
    ):
        import_eval_bench.model_of(label, "low")


@pytest.mark.parametrize(
    "first",
    [
        V2_SAMPLE.name,
        Path(V2_SAMPLE.name),
        str(Path("exports") / V2_SAMPLE.name),
        Path("exports") / V2_SAMPLE.name,
    ],
)
def test_each_eval_bench_export_keeps_its_own_price_table(
    import_tree, monkeypatch, first
):
    reports, results = import_tree
    # A newer table with every input rate doubled.
    newer = json.loads((results / "prices" / "2026-10-25.json").read_text())
    newer["date"] = "2026-11-01"
    for entry in newer["models"].values():
        if isinstance(entry.get("input"), (int, float)):
            entry["input"] *= 2
    (results / "prices" / "2026-11-01.json").write_text(json.dumps(newer))
    (reports / first).parent.mkdir(parents=True, exist_ok=True)
    (reports / first).write_bytes(V2_SAMPLE.read_bytes())
    later = json.loads(V2_SAMPLE.read_text())
    later["generatedAt"] = "2026-11-01"
    # A distinct run survives deduplication against the earlier export.
    later["rows"] = [later["rows"][0]]
    later["rows"][0]["runId"] = _synthetic_id(1001)
    second = "later-eval-bench.raw.json"
    (reports / second).write_text(json.dumps(later))
    v2 = import_eval_bench.import_eval_bench
    monkeypatch.setattr(
        import_eval_bench, "EVAL_BENCH_PRICE_TABLE", FIXTURE_PRICE_TABLE
    )
    monkeypatch.setattr(import_eval_bench, "SOURCES", ((first, v2),))
    alone = import_eval_bench.build(reports, results)
    monkeypatch.setattr(import_eval_bench, "SOURCES", ((first, v2), (second, v2)))
    # Publishing the later export: pin the earlier one, move the default forward.
    monkeypatch.setattr(
        import_eval_bench,
        "EVAL_BENCH_PRICE_TABLES",
        {V2_SAMPLE.name: FIXTURE_PRICE_TABLE},
    )
    monkeypatch.setattr(import_eval_bench, "EVAL_BENCH_PRICE_TABLE", "2026-11-01")
    files = import_eval_bench.build(reports, results)
    earlier = "2026-10-18-eval-bench.json.gz"
    # The earlier document is byte-identical; the later one uses the newer table.
    assert files[earlier] == alone[earlier]
    assert json.loads(files[earlier])["price_table"] == FIXTURE_PRICE_TABLE
    later_document = json.loads(files["2026-11-01-eval-bench.json.gz"])
    assert later_document["price_table"] == "2026-11-01"
    earlier_record = _v2_record(json.loads(alone[earlier]), 1)
    later_record = _v2_record(later_document, 1001)
    assert later_record["tokens"] == earlier_record["tokens"]
    # Only input doubles: 1000 * (4 - 2) / 1,000,000 adds $0.002.
    assert earlier_record["cost"]["usd"] == 0.0052
    assert later_record["cost"] == {
        "usd": pytest.approx(earlier_record["cost"]["usd"] + 0.002),
        "source": "published-rate",
        "reason": None,
    }


@pytest.mark.parametrize("compressed", [False, True])
def test_registered_v2_source_builds_with_deduplication_and_current_prices(
    import_tree, monkeypatch, capsys, compressed, result_store
):
    reports, results = import_tree
    source_name = V2_SAMPLE.name + (".gz" if compressed else "")
    source_bytes = V2_SAMPLE.read_bytes()
    (reports / source_name).write_bytes(
        gzip.compress(source_bytes) if compressed else source_bytes
    )
    legacy_name = "legacy.raw.json"
    (reports / legacy_name).write_text(
        json.dumps(
            {
                "rows": [
                    {
                        "launchRequestId": _synthetic_id(2),
                        "suite": "docs",
                        "task": "docs-cache-config",
                        "harness": "codex",
                        "model": "gpt-6.1-sol",
                        "phase": "synthetic",
                        "attempt": 1,
                        "verdict": "failed",
                        "score": 0.5,
                        "excludedBecause": None,
                    }
                ]
            }
        )
    )
    # Another published bundle is not a registered source but still owns its id.
    other = results / ("2026-10-17-other.json" + (".gz" if compressed else ""))
    sample, _, _ = import_eval_bench.import_eval_bench(
        reports / source_name,
        result_store.price_tables[FIXTURE_PRICE_TABLE],
        set(),
    )
    owned = _v2_record(sample, 3)
    config_hash = owned["harness"]["config_hash"]
    lb.write_document(
        other,
        {
            **sample,
            "id": "other",
            "date": "2026-10-17",
            "records": [owned],
            "harness_configs": {config_hash: sample["harness_configs"][config_hash]},
        },
    )
    monkeypatch.setattr(
        import_eval_bench, "EVAL_BENCH_PRICE_TABLE", FIXTURE_PRICE_TABLE
    )
    # Register v2 first: deduplication must not depend on SOURCES order.
    monkeypatch.setattr(
        import_eval_bench,
        "SOURCES",
        (
            (source_name, import_eval_bench.import_eval_bench),
            (legacy_name, import_eval_bench.import_rfd),
        ),
    )
    files = import_eval_bench.build(reports, results)
    output_name = "2026-10-18-eval-bench.json.gz"
    document = json.loads(files[output_name])
    ids = {record["run_id"] for record in document["records"]}
    assert _synthetic_id(2) not in ids
    assert _synthetic_id(2) + ":v2" in ids
    assert _synthetic_id(3) not in ids
    assert _synthetic_id(4) not in ids
    assert len(ids) == 9
    assert document["price_table"] == FIXTURE_PRICE_TABLE
    assert _v2_record(document, 1)["cost"]["usd"] == 0.0052
    legacy = json.loads(files["2026-10-06-rfd-calibration.json"])
    assert legacy["price_table"] == import_eval_bench.PRICE_TABLE
    assert (
        "skipped 2 already-published and 1 version-unrecorded rows"
        in capsys.readouterr().err
    )
    args = ["--reports", str(reports), "--results", str(results)]
    # A prior plain import must migrate without leaving duplicate storage forms.
    prior = results / output_name.removesuffix(".gz")
    prior.write_text(files[output_name], encoding="utf-8")
    assert import_eval_bench.main(args + ["--check"]) == 1
    assert import_eval_bench.main(args) == 0
    assert not prior.exists()
    output = results / output_name
    assert output.read_bytes().startswith(b"\x1f\x8b")
    for name, text in files.items():
        assert lb.read_document_text(results / name) == text
        if name.endswith(".json"):
            assert (results / name).read_bytes() == text.encode("utf-8")
    assert import_eval_bench.build(reports, results) == files
    assert (
        import_eval_bench.main(
            [
                "--reports",
                str(reports),
                "--results",
                str(results),
                "--check",
            ]
        )
        == 0
    )
    # Different gzip metadata is immaterial to --check.
    output.write_bytes(
        gzip.compress(files[output_name].encode(), compresslevel=1, mtime=123)
    )
    assert import_eval_bench.main(args + ["--check"]) == 0
    document["source"]["description"] = "Changed synthetic description"
    lb.write_document(output, document)
    assert import_eval_bench.main(args + ["--check"]) == 1
    assert output_name in capsys.readouterr().err
    lb.write_document(output, json.loads(files[output_name]))
    plain = output.with_suffix("")
    plain.write_text(files[output_name])
    assert import_eval_bench.main(args + ["--check"]) == 1
    assert "duplicate results document" in capsys.readouterr().err
    plain.unlink()
    output.write_bytes(b"\x1f\x8bcorrupt")
    assert import_eval_bench.main(args + ["--check"]) == 1


@pytest.mark.parametrize(
    ("label", "provider_id", "reasoning"),
    [
        ("agy:gemini-3.8-flash-high", "google/gemini-3.8-flash", "high"),
        ("agy:gemini-3.8-flash-low", "google/gemini-3.8-flash", "low"),
        ("agy:gemini-3.8-flash-medium", "google/gemini-3.8-flash", "medium"),
        ("agy:gemini-4-argon-high", "google/gemini-4-argon", "high"),
        ("agy:gemini-4-argon-low", "google/gemini-4-argon", "low"),
        ("agy:gemini-4-argon-medium", "google/gemini-4-argon", "medium"),
        ("google/gemini-3.8-flash", "google/gemini-3.8-flash", None),
        ("google/gemini-3.8-flash-high", "google/gemini-3.8-flash", "high"),
        ("google/gemini-3.8-flash-low", "google/gemini-3.8-flash", "low"),
        ("google/gemini-3.8-flash-medium", "google/gemini-3.8-flash", "medium"),
        ("together/qwen3.8-flash", "together/qwen3.8-flash", None),
        *[
            (name, "openai/" + name, None)
            for name in (
                "gpt-5.6-luna",
                "gpt-5.6-sol",
                "gpt-5.6-terra",
                "gpt-6-astra",
                "gpt-6-luna",
                "gpt-6-sol",
            )
        ],
        ("gpt-6.1-sol@xhigh", "openai/gpt-6.1-sol", "xhigh"),
        ("litellm-local-openai/openai/gpt-6.1-sol@high", "openai/gpt-6.1-sol", "high"),
    ],
)
def test_per_attempt_model_labels(label, provider_id, reasoning):
    assert import_eval_bench.model_of(label) == {
        "provider_id": provider_id,
        "reasoning": reasoning,
    }


def test_per_attempt_document_validates(v2_import, result_store):
    document, _, _ = v2_import
    loaded = result_store
    assert (
        lb.validate_document(
            "2026-10-18-eval-bench.json",
            document,
            price_tables=loaded.price_tables,
            exclusion_tags={e["excludes"] for e in loaded.changelog if e["excludes"]},
        )
        == []
    )


def test_per_attempt_checks_pass_through(tmp_path, result_store):
    raw = json.loads(V2_SAMPLE.read_text())
    checks = [
        {"name": "defect_line", "ok": True, "required": True},
        {"name": "read_evidence", "ok": True, "required": False},
    ]
    raw["rows"][0]["checks"] = checks
    raw["rows"][1]["checks"] = None
    path = tmp_path / V2_SAMPLE.name
    path.write_text(json.dumps(raw))
    loaded = result_store
    document, _, _ = import_eval_bench.import_eval_bench(
        path, loaded.price_tables["2026-10-18"], set()
    )
    assert _v2_record(document, 1)["checks"] == checks
    assert "checks" not in _v2_record(document, 2)
    assert lb.retirement(_v2_record(document, 1), [{"check": "defect_line"}]) is None
    assert (
        lb.validate_document(
            "2026-10-18-eval-bench.json",
            document,
            price_tables=loaded.price_tables,
            exclusion_tags={e["excludes"] for e in loaded.changelog if e["excludes"]},
        )
        == []
    )


def test_new_price_table_preserves_previous_entries_and_note(result_store):
    tables = result_store.price_tables
    previous, current = tables["2026-10-10"], tables["2026-10-18"]
    assert current.note == previous.note
    assert {name: current.models[name] for name in previous.models} == previous.models


def test_haiku_price_table_preserves_previous_entries_and_note(result_store):
    tables = result_store.price_tables
    previous, current = tables["2026-10-18"], tables["2026-10-25"]
    assert current.note == previous.note
    assert current.models == {
        **previous.models,
        "anthropic/claude-haiku-5-5": {
            "as_of": "2026-10-25",
            "cache": 0.01,
            "input": 0.10,
            "note": (
                "Published short-prompt rates; prompts over 100,000 tokens cost five "
                "times these rates, so such runs record below their true cost."
            ),
            "output": 0.50,
            "reference": "https://www.anthropic.com/claude-haiku-5-5",
            "source": "published-rate",
        },
    }


@pytest.mark.parametrize(
    ("model", "rates", "cost"),
    [
        ("gpt-6.2-sol", (2.0, 0.10, 10.0), 0.0052),
        ("gpt-6.2-astra", (8.0, 0.40, 40.0), 0.0208),
    ],
)
def test_gpt_6_2_import_uses_the_new_default_price_table(
    import_tree, monkeypatch, result_store, model, rates, cost
):
    previous = result_store.price_tables["2026-11-03"]
    current = result_store.price_tables["2026-12-12"]
    assert current.note == previous.note
    assert {name: current.models[name] for name in previous.models} == previous.models
    assert current.models.keys() - previous.models.keys() == {
        "openai/gpt-6.2-sol",
        "openai/gpt-6.2-astra",
    }
    input_rate, cache, output = rates
    assert current.models[f"openai/{model}"] == {
        "as_of": "2026-12-12",
        "input": input_rate,
        "cache": cache,
        "output": output,
        "note": previous.models["openai/gpt-6.1-sol"]["note"],
        "reference": "https://developers.openai.com/api/docs/pricing",
        "source": "published-rate",
    }
    reports, results = import_tree
    raw = json.loads(V2_SAMPLE.read_text())
    raw["generatedAt"] = current.date
    raw["rows"] = [{**raw["rows"][0], "cls": "codex", "model": model}]
    (reports / "current.json").write_text(json.dumps(raw))
    monkeypatch.setattr(
        import_eval_bench,
        "SOURCES",
        (("current.json", import_eval_bench.import_eval_bench),),
    )
    files = import_eval_bench.build(reports, results)
    document = json.loads(files["2026-12-12-eval-bench.json.gz"])
    assert document["price_table"] == current.date
    assert document["records"][0]["cost"] == {
        "usd": cost,
        "source": "published-rate",
        "reason": None,
    }


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"model": "unknown-model"}, "unknown model label"),
        ({"excludedBecause": "pre-UNKNOWN"}, "neither infra:<reason>"),
        ({"windowLimited": "true"}, "windowLimited must be a boolean"),
        ({"windowLimited": None}, "windowLimited must be a boolean"),
    ],
)
def test_import_rejects_invalid_record_metadata(
    import_tree, monkeypatch, change, error
):
    reports, results = import_tree
    raw = json.loads(V2_SAMPLE.read_text())
    raw["rows"] = [{**raw["rows"][0], **change}]
    (reports / "incoming.json").write_text(json.dumps(raw))
    monkeypatch.setattr(
        import_eval_bench,
        "SOURCES",
        (("incoming.json", import_eval_bench.import_eval_bench),),
    )
    with pytest.raises(import_eval_bench.SourceError, match=error):
        import_eval_bench.build(reports, results)


def test_import_replaces_published_regrades_in_place(import_tree, monkeypatch, capsys):
    reports, results = import_tree
    raw = json.loads(V2_SAMPLE.read_text())
    first, second = raw["rows"][:2]
    raw["rows"] = [first, second]
    (reports / "early.json").write_text(json.dumps(raw))
    v2 = import_eval_bench.import_eval_bench
    monkeypatch.setattr(import_eval_bench, "SOURCES", (("early.json", v2),))
    monkeypatch.setattr(
        import_eval_bench,
        "EVAL_BENCH_PRICE_TABLES",
        {"early.json": FIXTURE_PRICE_TABLE},
    )
    args = ["--reports", str(reports), "--results", str(results)]
    assert import_eval_bench.main(args) == 0
    original_name = "2026-10-18-eval-bench.json.gz"
    original = lb.load_results(results).documents[original_name]
    checks_name = "2026-10-18-eval-bench.checks.json.gz"
    checks = {
        **dict(
            zip(
                ("run_id", "task", "task_version", "attempt"),
                lb.check_identity(original["records"][0]),
            )
        ),
        "checks": [{"name": "result", "ok": True, "required": True}],
    }
    lb.write_document_text(
        results / checks_name,
        json.dumps({"schema": 1, "document": "eval-bench", "runs": [checks]}),
    )
    later = {
        **raw,
        "generatedAt": "2026-12-12",
        "rows": [
            {**first, "verdict": "failed", "score": 0.25, "windowLimited": True},
            {**second, "excludedBecause": "pre-CODEXEFFORT-01"},
        ],
    }
    (reports / "late.json").write_text(json.dumps(later))
    monkeypatch.setattr(
        import_eval_bench, "SOURCES", (("early.json", v2), ("late.json", v2))
    )
    assert import_eval_bench.main(args + ["--check"]) == 1
    assert import_eval_bench.main(args) == 0
    assert "replaced regraded run" in capsys.readouterr().err
    loaded = lb.load_results(results)
    assert list(loaded.documents) == [original_name]
    document = loaded.documents[original_name]
    assert document["price_table"] == FIXTURE_PRICE_TABLE
    assert document["records"][0] == {
        **original["records"][0],
        "verdict": "failed",
        "score": 0.25,
        "windowLimited": True,
    }
    assert document["records"][1] == {
        **original["records"][1],
        "excludedBecause": "pre-CODEXEFFORT-01",
    }
    assert import_eval_bench.main(args + ["--check"]) == 0
    assert "replaced regraded run" not in capsys.readouterr().err

    # A later export clears the tag without changing the verdict.
    correction = {
        **raw,
        "generatedAt": "2026-12-13",
        "rows": [{**first, "verdict": "failed", "score": 0.25}, second],
    }
    (reports / "correction.json").write_text(json.dumps(correction))
    monkeypatch.setattr(
        import_eval_bench,
        "SOURCES",
        (("early.json", v2), ("late.json", v2), ("correction.json", v2)),
    )
    assert import_eval_bench.main(args + ["--check"]) == 1
    assert import_eval_bench.main(args) == 0
    corrected = lb.load_results(results).documents[original_name]["records"]
    assert corrected[0] == document["records"][0]
    assert corrected[1] == original["records"][1]
    assert import_eval_bench.main(args + ["--check"]) == 0


@pytest.mark.parametrize("same_day", [False, True])
def test_fresh_import_replays_regrades_and_flags(import_tree, monkeypatch, same_day):
    reports, results = import_tree
    raw = json.loads(V2_SAMPLE.read_text())
    first, second = raw["rows"][:2]
    third = next(row for row in raw["rows"] if row["runId"] == _synthetic_id(3))
    later_date = raw["generatedAt"] if same_day else "2026-12-12"
    corrected_checks = [{"name": "corrected", "ok": True, "required": True}]
    sources = [
        ("early.json", raw["generatedAt"], [first, second]),
        (
            "late.json",
            later_date,
            [
                {**first, "verdict": "failed", "score": 0.25, "windowLimited": True},
                {**second, "excludedBecause": "pre-CODEXEFFORT-01"},
                third,
            ],
        ),
        (
            "correction.json",
            later_date,
            [{**first, "verdict": "passed", "score": 0.75, "checks": corrected_checks}],
        ),
    ]
    v2 = import_eval_bench.import_eval_bench
    monkeypatch.setattr(
        import_eval_bench, "EVAL_BENCH_PRICE_TABLE", FIXTURE_PRICE_TABLE
    )
    args = ["--reports", str(reports), "--results", str(results)]
    for name, date, rows in sources:
        (reports / name).write_text(
            json.dumps({**raw, "generatedAt": date, "rows": rows})
        )
    registered = tuple((name, v2) for name, _, _ in sources)
    monkeypatch.setattr(import_eval_bench, "SOURCES", registered[:2])

    assert import_eval_bench.main(args) == 0
    assert import_eval_bench.main(args + ["--check"]) == 0
    original_name = "2026-10-18-eval-bench.json.gz"
    documents = lb.load_results(results).documents
    first_record = _v2_record(documents[original_name], 1)
    assert first_record["verdict"] == "failed"
    assert first_record["windowLimited"] is True
    assert (
        _v2_record(documents[original_name], 2)["excludedBecause"]
        == "pre-CODEXEFFORT-01"
    )
    late_document = documents[f"{later_date}-eval-bench.json.gz"]
    assert _v2_record(late_document, 3)["verdict"] == third["verdict"]

    monkeypatch.setattr(import_eval_bench, "SOURCES", registered)
    assert import_eval_bench.main(args) == 0
    assert import_eval_bench.main(args + ["--check"]) == 0
    documents = lb.load_results(results).documents
    corrected = _v2_record(documents[original_name], 1)
    assert (corrected["verdict"], corrected["score"]) == ("passed", 0.75)
    assert corrected["checks"] == corrected_checks
    assert corrected["windowLimited"] is True
    assert import_eval_bench.grading_mismatches(reports, documents) == []

    published = {
        path.name: lb.read_document_text(path) for path in lb.result_paths(results)
    }
    for name in published:
        (results / name).unlink()
    assert import_eval_bench.build(reports, results) == published


def test_refresh_keeps_stored_records_in_run_id_order(import_tree, monkeypatch):
    reports, results = import_tree
    raw = json.loads(V2_SAMPLE.read_text())
    first, second = raw["rows"][:2]
    source = reports / "source.json"
    source.write_text(
        json.dumps({**raw, "rows": [{**first, "windowLimited": True}, second]})
    )
    v2 = import_eval_bench.import_eval_bench
    monkeypatch.setattr(
        import_eval_bench, "EVAL_BENCH_PRICE_TABLE", FIXTURE_PRICE_TABLE
    )
    monkeypatch.setattr(import_eval_bench, "SOURCES", ((source.name, v2),))
    args = ["--reports", str(reports), "--results", str(results)]
    assert import_eval_bench.main(args) == 0

    source.write_text(json.dumps({**raw, "rows": [second]}))
    (reports / "later.json").write_text(
        json.dumps(
            {
                **raw,
                "generatedAt": "2026-12-12",
                "rows": [{**first, "verdict": "failed"}],
            }
        )
    )
    monkeypatch.setattr(
        import_eval_bench, "SOURCES", ((source.name, v2), ("later.json", v2))
    )
    assert import_eval_bench.main(args) == 0
    document = lb.load_results(results).documents["2026-10-18-eval-bench.json.gz"]
    assert [record["run_id"] for record in document["records"]] == [
        first["runId"],
        second["runId"],
    ]
    assert document["records"][0]["verdict"] == "failed"
    assert document["records"][0]["windowLimited"] is True
    assert import_eval_bench.main(args + ["--check"]) == 0


def test_refresh_false_window_flag_preserves_omission_and_clears_true(import_tree, monkeypatch):
    reports, results = import_tree
    raw = json.loads(V2_SAMPLE.read_text())
    first, second = raw["rows"][:2]
    source = reports / "source.json"
    source.write_text(json.dumps({**raw, "rows": [{**first, "windowLimited": True}, second]}))
    v2 = import_eval_bench.import_eval_bench
    monkeypatch.setattr(import_eval_bench, "EVAL_BENCH_PRICE_TABLE", FIXTURE_PRICE_TABLE)
    monkeypatch.setattr(import_eval_bench, "SOURCES", ((source.name, v2),))
    args = ["--reports", str(reports), "--results", str(results)]
    assert import_eval_bench.main(args) == 0
    original = lb.load_results(results).documents["2026-10-18-eval-bench.json.gz"]

    later = reports / "later.json"
    later.write_text(json.dumps({
        **raw,
        "generatedAt": "2026-12-12",
        "rows": [{"windowLimited": False, **second}],
    }))
    monkeypatch.setattr(import_eval_bench, "SOURCES", ((source.name, v2), (later.name, v2)))
    assert import_eval_bench.main(args + ["--check"]) == 0

    later.write_text(json.dumps({
        **raw,
        "generatedAt": "2026-12-12",
        "rows": [{**row, "windowLimited": False} for row in (first, second)],
    }))
    assert import_eval_bench.main(args) == 0
    refreshed = lb.load_results(results).documents
    assert refreshed["2026-10-18-eval-bench.json.gz"]["records"] == [
        {**original["records"][0], "windowLimited": False}, original["records"][1]
    ]
    assert import_eval_bench.grading_mismatches(reports, refreshed) == []


@pytest.mark.parametrize("suffix", [".json", ".json.gz"])
def test_import_writes_rendered_text_and_removes_alternate_storage(
    tmp_path, monkeypatch, suffix
):
    name = "2026-10-18-eval-bench" + suffix
    text = '{ "id": "eval-bench", "records": [] }\n'
    monkeypatch.setattr(import_eval_bench, "build", lambda *_: {name: text})

    def no_json_round_trip(*_):
        pytest.fail("rendered document must not be parsed or rendered again")

    monkeypatch.setattr(import_eval_bench.json, "loads", no_json_round_trip)
    monkeypatch.setattr(lb, "render_document", no_json_round_trip)
    sibling = tmp_path / (
        name.removesuffix(".gz") if suffix.endswith(".gz") else name + ".gz"
    )
    sibling.write_bytes(b"previous document")
    assert (
        import_eval_bench.main(["--reports", str(tmp_path), "--results", str(tmp_path)])
        == 0
    )
    assert lb.read_document_text(tmp_path / name) == text
    assert not sibling.exists()


def test_import_failed_migration_preserves_plain_sibling(tmp_path, monkeypatch):
    name = "2026-10-18-eval-bench.json.gz"
    monkeypatch.setattr(import_eval_bench, "build", lambda *_: {name: "{}\n"})
    sibling = tmp_path / name.removesuffix(".gz")
    sibling.write_bytes(b"previous document")

    def fail_write(*_):
        raise OSError("disk full")

    monkeypatch.setattr(lb, "write_document_text", fail_write)
    with pytest.raises(OSError, match="disk full"):
        import_eval_bench.main(["--reports", str(tmp_path), "--results", str(tmp_path)])
    assert sibling.read_bytes() == b"previous document"
    assert not (tmp_path / name).exists()


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"runId": "synthetic-other"},
        {"task": "synthetic-other"},
        {"taskVersion": 99},
        {"attempt": 99},
        {"checks": [{"name": "result", "ok": False, "required": True}]},
        {"checks": []},
        {"checks": None},
    ],
)
def test_checks_companion_matches_only_the_published_grading(
    tmp_path, change, result_store
):
    raw = json.loads(V2_SAMPLE.read_text())
    row = raw["rows"][0]
    row["checks"] = [{"name": "result", "ok": True, "required": True}]
    raw["rows"] = [row]
    source = tmp_path / "synthetic.raw.json"
    source.write_text(json.dumps(raw))
    table = result_store.price_tables[FIXTURE_PRICE_TABLE]
    document, _, _ = import_eval_bench.import_eval_bench(source, table, set())
    document["records"][0].pop("checks")
    document["records"][0]["score"] = 1
    target = tmp_path / "2026-10-18-eval-bench.json.gz"
    lb.write_document(target, document)
    original = target.read_bytes()
    row.update(change)
    source.write_text(json.dumps(raw))
    args = [
        "--results",
        str(tmp_path),
        "--checks-source",
        str(source),
        "--checks-document",
        target.name,
    ]
    assert import_eval_bench.main(args + ["--check"]) == 1
    assert import_eval_bench.main(args) == 0
    companion = tmp_path / "2026-10-18-eval-bench.checks.json.gz"
    first = companion.read_bytes()
    value = json.loads(gzip.decompress(first))
    assert value["schema"] == 1 and value["document"] == document["id"]
    assert len(value["runs"]) == (0 if change else 1)
    assert import_eval_bench.main(args) == 0
    assert companion.read_bytes() == first
    assert target.read_bytes() == original
    assert import_eval_bench.main(args + ["--check"]) == 0
    lb.write_document_text(companion, json.dumps({**value, "runs": [{"stale": True}]}))
    assert import_eval_bench.main(args + ["--check"]) == 1
    assert target.read_bytes() == original


def test_checks_companion_score_tolerance_inline_checks_and_sorting(
    tmp_path, result_store
):
    raw = json.loads(V2_SAMPLE.read_text())
    template = raw["rows"][0]
    checks = [
        {"name": "first", "ok": True, "required": True},
        {"name": "second", "ok": False, "required": False},
    ]
    raw["rows"] = [
        {**template, "runId": f"synthetic-{i}", "checks": checks, "score": score}
        for i, score in enumerate([0.50004, 0.50006, None, 0.5, 0.5])
    ]
    source = tmp_path / "synthetic.raw.json"
    source.write_text(json.dumps(raw))
    table = result_store.price_tables[FIXTURE_PRICE_TABLE]
    document, _, _ = import_eval_bench.import_eval_bench(source, table, set())
    for record in document["records"][:-1]:
        record.pop("checks")
    document["records"].reverse()
    target = tmp_path / "2026-10-18-eval-bench.json.gz"
    lb.write_document(target, document)
    files = import_eval_bench.build_checks(source, target)
    companion = json.loads(next(iter(files.values())))
    assert [run["run_id"] for run in companion["runs"]] == [
        "synthetic-0",
        "synthetic-3",
    ]


@pytest.mark.parametrize("regrade_again", [False, True], ids=["price-only", "regrade"])
def test_repinned_export_prices_the_models_its_new_table_adds(
    import_tree, monkeypatch, capsys, regrade_again
):
    """Moving a published export to a newer table prices runs the older table lacked."""
    reports, results = import_tree
    raw = json.loads(V2_SAMPLE.read_text())
    first, second = raw["rows"][:2]
    # gpt-6.2-sol is absent from the fixture table, so its run publishes cost unknown.
    raw["rows"] = [{**first, "cls": "codex", "model": "gpt-6.2-sol"}, second]
    (reports / "early.json").write_text(json.dumps(raw))
    v2 = import_eval_bench.import_eval_bench
    regrade = {**raw["rows"][0], "verdict": "failed", "score": 0.0}
    (reports / "late.json").write_text(json.dumps({
        **raw, "generatedAt": "2026-12-12", "rows": [regrade]
    }))
    monkeypatch.setattr(
        import_eval_bench, "SOURCES", (("early.json", v2), ("late.json", v2))
    )
    monkeypatch.setattr(
        import_eval_bench,
        "EVAL_BENCH_PRICE_TABLES",
        {"early.json": FIXTURE_PRICE_TABLE},
    )
    args = ["--reports", str(reports), "--results", str(results)]
    assert import_eval_bench.main(args) == 0
    name = f"{raw['generatedAt']}-eval-bench.json.gz"
    before = lb.load_results(results).documents[name]["records"]
    unpriced = next(
        r for r in before if r["model"]["provider_id"] == "openai/gpt-6.2-sol"
    )
    assert unpriced["verdict"] == "failed"
    assert unpriced["score"] == 0.0
    assert unpriced["cost"] == {
        "usd": None,
        "source": "unknown",
        "reason": "model_not_in_price_table",
    }
    checks = {
        **{key: unpriced[key] for key in ("run_id", "task", "task_version", "attempt")},
        "checks": [{"name": "result", "ok": False, "required": True}],
    }
    companion = results / name.replace(".json.gz", ".checks.json.gz")
    lb.write_document_text(
        companion,
        json.dumps({"schema": 1, "document": "eval-bench", "runs": [checks]}),
    )
    original_checks = companion.read_bytes()
    capsys.readouterr()
    # A newer table: every earlier entry unchanged, plus the missing model.
    newer = json.loads((results / "prices" / f"{FIXTURE_PRICE_TABLE}.json").read_text())
    newer["date"] = "2026-12-20"
    rates = {"input": 2.0, "cache": 0.1, "output": 10.0}
    newer["models"]["openai/gpt-6.2-sol"] = {
        **rates,
        "as_of": "2026-12-12",
        "note": None,
        "reference": "https://developers.openai.com/api/docs/pricing",
        "source": "published-rate",
    }
    (results / "prices" / "2026-12-20.json").write_text(json.dumps(newer))
    monkeypatch.setattr(
        import_eval_bench, "EVAL_BENCH_PRICE_TABLES", {"early.json": "2026-12-20"}
    )
    updated = {"verdict": "passed", "score": 1.0}
    if regrade_again:
        (reports / "late.json").write_text(
            json.dumps(
                {**raw, "generatedAt": "2026-12-12", "rows": [{**regrade, **updated}]}
            )
        )
    assert import_eval_bench.main(args + ["--check"]) == 1
    assert import_eval_bench.main(args) == 0
    document = lb.load_results(results).documents[name]
    assert document["price_table"] == "2026-12-20"
    after = {r["run_id"]: r for r in document["records"]}
    tokens = unpriced["tokens"]
    expected = sum(tokens[key] * rates[key] for key in rates) / 1_000_000
    assert after[unpriced["run_id"]] == {
        **unpriced,
        **(updated if regrade_again else {"checks": checks["checks"]}),
        "cost": {
            "usd": pytest.approx(expected),
            "source": "published-rate",
            "reason": None,
        },
    }
    # Every other record keeps every field, its cost included.
    assert [r for r in document["records"] if r["run_id"] != unpriced["run_id"]] == [
        r for r in before if r["run_id"] != unpriced["run_id"]
    ]
    stderr = capsys.readouterr().err
    if regrade_again:
        assert json.loads(gzip.decompress(companion.read_bytes()))["runs"] == []
        assert f"replaced regraded run {unpriced['run_id']} (failed -> passed)" in stderr
    else:
        assert companion.read_bytes() == original_checks
        assert "replaced regraded run" not in stderr
    assert import_eval_bench.main(args + ["--check"]) == 0
