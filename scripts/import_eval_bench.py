"""Import the published eval-bench evidence into ``results/`` (PDK-04).

The sources are the sanitized raw files published beside the eval-bench
reports, one results document per source:

* ``REPORT-rfd-calibration-2026-10-06.raw.json``: review, fix and docs across
  the frontier and open-weight combos;
* ``REPORT-hrf-calibration-2026-10-07.raw.json``: hard-review and hard-fix;
* ``REPORT-ossharn-04-gym-matrix-2026-09-29.raw.json``: coding, four
  open-weight harnesses x six hosted routes (the open-weight breadth), plus the
  post-KIMIEMPTY-01 rerun;
* ``REPORT-omt-08-local-80b-gym-rows-2026-09-30.raw.json``: coding on a local
  model in the same four harnesses.

Every comparability boundary is kept: a row a report excluded keeps its
``excludedBecause`` tag, infrastructure rows are tagged ``infra:<verdict>``,
and every legacy row stays at task_version 1, the version it was graded at (the
seven tasks PDK-03 scrubbed are at version 2 only from then on). The sources
supply token counts from the per-run export where the bench measured them; runs
without measurements keep null tokens and unknown cost. Wall times and harness
versions remain unrecorded. The frontier coding and rca aggregates in the eval-bench report
have no published per-attempt rows in these four sources, so they are not imported.
The per-attempt eval-bench-evidence/v2 importer preserves recorded task versions,
tokens and wall times from the registered exports.

    python3 scripts/import_eval_bench.py --reports DIR            # write results/
    python3 scripts/import_eval_bench.py --reports DIR --check    # fail if results/ differs
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

import leaderboard

# 2026-10-10 lacks Claude Sonnet 5.5. Every rate shared with 2026-10-25
# is identical, so using the later table changes no other price.
PRICE_TABLE = "2026-10-25"
EVAL_BENCH_PRICE_TABLE = "2026-12-12"
#: Each published eval-bench export keeps the price table it was published with,
#: so registering a later export at a newer table never re-renders an earlier
#: document. A source not listed here is priced at EVAL_BENCH_PRICE_TABLE.
EVAL_BENCH_PRICE_TABLES: dict[str, str] = {
    "REPORT-eval-bench-2026-10-29.raw.json.gz": "2026-10-25",
    "REPORT-eval-bench-2026-11-18.raw.json.gz": "2026-11-03",
    "REPORT-eval-bench-2026-11-22.raw.json.gz": "2026-11-03",
    # Re-pinned from 2026-12-12: that table lacked models this document ran (changelog, 2026-12-16).
    "REPORT-eval-bench-2026-12-13.raw.json.gz": "2026-12-16",
    "REPORT-eval-bench-2026-12-20.raw.json.gz": "2026-12-16",
}
#: The paddock bench runner; its documents are trusted by default (CONTRIBUTING.md).
RUNNER = leaderboard.PADDOCK_BENCH_RUNNER
PROXY_PREFIX = "litellm-local-openai/"

#: Fleet worker class -> (harness CLI, how it reaches the model).
WORKER_CLASSES: dict[str, tuple[str, str]] = {
    "claude-code": ("claude-code", "vendor"),
    "codex": ("codex", "vendor"),
    "gemini": ("antigravity", "vendor"),
    # Hermes Agent reaches its model through the same proxy.
    "hermes": ("hermes", "openai-compatible-proxy"),
    "oss-claude-code": ("claude-code", "openai-compatible-proxy"),
    "oss-codex": ("codex", "openai-compatible-proxy"),
    "oss-opencode": ("opencode", "openai-compatible-proxy"),
    "oss-pi": ("pi", "openai-compatible-proxy"),
}

#: Fleet model label (proxy prefix stripped) -> (provider id, reasoning level).
MODELS: dict[str, tuple[str, str | None]] = {
    "claude-opus-5-5": ("anthropic/claude-opus-5-5", None),
    "claude-sonnet-5-5": ("anthropic/claude-sonnet-5-5", None),
    "claude-sonnet-5": ("anthropic/claude-sonnet-5", None),
    "claude-haiku-4-5": ("anthropic/claude-haiku-4-5", None),
    "claude-haiku-5-5": ("anthropic/claude-haiku-5-5", None),
    "gpt-6.1-sol": ("openai/gpt-6.1-sol", None),
    "gpt-6.2-sol": ("openai/gpt-6.2-sol", None),
    "gpt-6.2-astra": ("openai/gpt-6.2-astra", None),
    "gpt-5.6-luna": ("openai/gpt-5.6-luna", None),
    "gpt-5.6-sol": ("openai/gpt-5.6-sol", None),
    "gpt-5.6-terra": ("openai/gpt-5.6-terra", None),
    "gpt-6-astra": ("openai/gpt-6-astra", None),
    "gpt-6-luna": ("openai/gpt-6-luna", None),
    "gpt-6-sol": ("openai/gpt-6-sol", None),
    # Frontier models run in another vendor's harness through the proxy.
    "anthropic/claude-opus-5-5": ("anthropic/claude-opus-5-5", None),
    "anthropic/claude-sonnet-5-5": ("anthropic/claude-sonnet-5-5", None),
    "anthropic/claude-haiku-5-5": ("anthropic/claude-haiku-5-5", None),
    "openai/gpt-6.1-sol": ("openai/gpt-6.1-sol", None),
    "openai/gpt-6.2-sol": ("openai/gpt-6.2-sol", None),
    "openai/gpt-6.2-astra": ("openai/gpt-6.2-astra", None),
    "openai/gpt-5.6-luna": ("openai/gpt-5.6-luna", None),
    "openai/gpt-5.6-sol": ("openai/gpt-5.6-sol", None),
    "openai/gpt-5.6-terra": ("openai/gpt-5.6-terra", None),
    "openai/gpt-6-astra": ("openai/gpt-6-astra", None),
    "openai/gpt-6-luna": ("openai/gpt-6-luna", None),
    "openai/gpt-6-sol": ("openai/gpt-6-sol", None),
    "agy:gemini-3.1-pro-high": ("google/gemini-3.1-pro", "high"),
    "agy:gemini-3.8-flash-high": ("google/gemini-3.8-flash", "high"),
    "agy:gemini-3.8-flash-low": ("google/gemini-3.8-flash", "low"),
    "agy:gemini-3.8-flash-medium": ("google/gemini-3.8-flash", "medium"),
    "agy:gemini-4-argon-high": ("google/gemini-4-argon", "high"),
    "agy:gemini-4-argon-low": ("google/gemini-4-argon", "low"),
    "agy:gemini-4-argon-medium": ("google/gemini-4-argon", "medium"),
    "gemini-4-argon": ("google/gemini-4-argon", None),
    "google/gemini-4-argon": ("google/gemini-4-argon", None),
    "google/gemini-3.8-flash": ("google/gemini-3.8-flash", None),
    "google/gemini-3.8-flash-high": ("google/gemini-3.8-flash", "high"),
    "google/gemini-3.8-flash-low": ("google/gemini-3.8-flash", "low"),
    "google/gemini-3.8-flash-medium": ("google/gemini-3.8-flash", "medium"),
    "google/gemini-4-hydrogen": ("google/gemini-4-hydrogen", None),
    "google/gemini-4-neon": ("google/gemini-4-neon", None),
    "fireworks/qwen3.8-max": ("fireworks/qwen3.8-max", None),
    "fireworks/qwen3.8-27b": ("fireworks/qwen3.8-27b", None),
    "openrouter/qwen3.8-27b": ("openrouter/qwen3.8-27b", None),
    "fireworks/kimi-k3": ("fireworks/kimi-k3", None),
    "kimi-k3": ("moonshot/kimi-k3", None),
    "glm-5.2": ("zai/glm-5.2", None),
    "baseten/glm-5.3-flash": ("baseten/glm-5.3-flash", None),
    "together/deepseek-v4.1-flash": ("together/deepseek-v4.1-flash", None),
    "together/qwen3.8-flash": ("together/qwen3.8-flash", None),
    "xai/grok-4.7": ("xai/grok-4.7", None),
    "local/qwen3-coder-next-80b-a3b-6bit": (
        "local/qwen3-coder-next-80b-a3b-6bit",
        None,
    ),
}

# Fixed-effort proxy routes encode their reasoning level in the route name.
for _provider_id in (
    "anthropic/claude-opus-5-5",
    "anthropic/claude-sonnet-5-5",
    "anthropic/claude-haiku-5-5",
    "openai/gpt-6.1-sol",
    "openai/gpt-6.2-sol",
    "openai/gpt-6.2-astra",
    "openai/gpt-5.6-terra",
    "openai/gpt-6-luna",
):
    for _level in ("low", "medium", "high", "xhigh", "max"):
        MODELS[f"{_provider_id}-{_level}"] = (_provider_id, _level)

#: The RFD export's tag for an infrastructure row, mapped to the schema's.
RFD_INFRA_PREFIX = "infra_or_quarantine:"

#: HRF rows the report excluded through its infrastructure list but the raw
#: export left unmarked. The report's per-task table shows no valid run for
#: these (its hard-review totals give this combo 7/7), so they keep that
#: exclusion here.
HRF_SOURCE_EXCLUDED = frozenset(
    {
        "lrq_89008b02-2e0a-40c6-9877-cd1f92e3e5b5",  # hard-review-clean-long
        "lrq_b2b9724f-c9cb-43c5-9619-accc3539a653",  # hard-review-decoy-decision-replies
        "lrq_2cda1415-da4a-49f7-b6c4-dc5e3df67ebb",  # hard-review-decoy-job-leases
        "lrq_26d9718a-2760-4308-9695-a8357b3a78ba",  # hard-review-multi-defect-outbox
        "lrq_3c0e0b03-fc17-4ecc-ac05-99aa742e686e",  # hard-review-multi-defect-tool-calls
    }
)
SOURCE_EXCLUDED_TAG = "infra:source_infra_list"


class SourceError(ValueError):
    """A source row cannot be mapped onto the schema."""


def descriptor(worker_class: str, **extra: str) -> dict[str, str]:
    try:
        harness, transport = WORKER_CLASSES[worker_class]
    except KeyError:
        raise SourceError(f"unknown worker class {worker_class!r}") from None
    return {
        "harness": harness,
        "model_transport": transport,
        "runner": RUNNER,
        "worker_class": worker_class,
        **extra,
    }


def model_of(label: str, reasoning_level: str | None = None) -> dict[str, str | None]:
    name = label[len(PROXY_PREFIX) :] if label.startswith(PROXY_PREFIX) else label
    name, separator, effort = name.partition("@")
    try:
        provider_id, reasoning = MODELS[name]
    except KeyError:
        raise SourceError(f"unknown model label {label!r}") from None
    if separator:
        if not effort:
            raise SourceError(f"model label {label!r} has an empty reasoning suffix")
        reasoning = effort
    elif reasoning is None:
        reasoning = reasoning_level
    if reasoning_level is not None and reasoning_level != reasoning:
        raise SourceError(
            f"model label {label!r} contradicts reasoningLevel {reasoning_level!r}"
        )
    return {"provider_id": provider_id, "reasoning": reasoning}


def excluded_because(verdict: str, tag: str | None) -> str | None:
    if tag and tag.startswith(RFD_INFRA_PREFIX):
        return "infra:" + tag[len(RFD_INFRA_PREFIX) :]
    if tag:
        return tag
    return f"infra:{verdict}" if verdict in leaderboard.INFRA_VERDICTS else None


class Builder:
    """Collects one document's records and the harness configs they use."""

    def __init__(self, table: leaderboard.PriceTable) -> None:
        self.table = table
        self.configs: dict[str, dict[str, str]] = {}
        self.records: list[dict[str, Any]] = []

    def add(
        self,
        *,
        run_id: str,
        suite: str,
        task: str,
        attempt: int | None,
        config: dict[str, str],
        model_label: str,
        verdict: str,
        score: float | None,
        excluded: str | None,
        task_version: int = 1,
        tokens: dict[str, int | None] | None = None,
        wall_seconds: float | None = None,
        reasoning_level: str | None = None,
        checks: list[dict[str, Any]] | None = None,
        window_limited: bool | None = None,
    ) -> None:
        if not run_id:
            raise SourceError(f"{task}: a source row has no run id")
        key = leaderboard.config_hash(config)
        self.configs[key] = config
        model = model_of(model_label, reasoning_level)
        if tokens is None:
            tokens = {"input": None, "cache": None, "output": None}
        record: dict[str, Any] = {
            "run_id": run_id,
            "suite": suite,
            "task": task,
            "task_version": task_version,
            "attempt": attempt,
            "harness": {
                "name": config["harness"],
                "version": None,
                "config_hash": key,
            },
            "model": model,
            "verdict": verdict,
            "score": score,
            "tokens": tokens,
            "wall_seconds": wall_seconds,
            "paddock_commit": None,
            "excludedBecause": excluded_because(verdict, excluded),
            "cost": leaderboard.price_cost(
                tokens, str(model["provider_id"]), self.table
            ),
        }
        # The grader's named sub-checks for this grading, when the source recorded them.
        # A record without them leaves its checkpoints unverified; an empty list would not.
        if checks is not None:
            record["checks"] = [
                {"name": c["name"], "ok": c["ok"], "required": c["required"]}
                for c in checks
            ]
        if window_limited is not None:
            record["windowLimited"] = window_limited
        self.records.append(record)

    def document(
        self, *, id: str, date: str, description: str, evidence: str
    ) -> dict[str, Any]:
        return {
            "schema": leaderboard.SCHEMA,
            "id": id,
            "date": date,
            "source": {
                "kind": "import",
                "description": description,
                "evidence": evidence,
            },
            "price_table": self.table.date,
            "harness_configs": dict(sorted(self.configs.items())),
            "records": sorted(self.records, key=lambda r: r["run_id"]),
        }


def _load(path: Path) -> dict[str, Any]:
    return json.loads(leaderboard.read_document_text(path))


def unlaunched_id(source: str, row: dict[str, Any], *fields: str) -> str:
    """A stable run id for an infrastructure row that never got a launch request."""
    return ":".join(["unlaunched", source, *(str(row[name]) for name in fields)])


def import_rfd(
    path: Path,
    table: leaderboard.PriceTable,
    measured_tokens: dict[str, dict[str, int]] | None = None,
) -> dict[str, Any]:
    builder = Builder(table)
    measured_tokens = measured_tokens or {}
    for row in _load(path)["rows"]:
        fields = ("suite", "task", "harness", "model", "phase", "attempt")
        run_id = row["launchRequestId"] or unlaunched_id("rfd", row, *fields)
        builder.add(
            run_id=run_id,
            tokens=measured_tokens.get(run_id),
            suite=row["suite"],
            task=row["task"],
            attempt=row["attempt"],
            config=descriptor(row["harness"]),
            model_label=row["model"],
            verdict=row["verdict"],
            score=row["score"],
            excluded=row["excludedBecause"],
        )
    return builder.document(
        id="rfd-calibration",
        date="2026-10-06",
        description=(
            "RFD calibration: review, fix and docs suites across frontier and open-weight "
            "harness x model combinations, run on the Agent OS fleet at low priority. "
            "Comparability gates: docs after GYMDOCS-01, Gemini review after GYMAGY-02, "
            "fix-corrupt-refresh-checkpoint after RFDFIX-01."
        ),
        evidence=f"{path.name} (sanitized per-attempt rows; no submissions or hidden cases)",
    )


def import_hrf(
    path: Path,
    table: leaderboard.PriceTable,
    measured_tokens: dict[str, dict[str, int]] | None = None,
) -> dict[str, Any]:
    builder = Builder(table)
    measured_tokens = measured_tokens or {}
    for row in _load(path)["rows"]:
        fields = ("category", "task", "cls", "model", "phase", "attempt")
        run_id = row["lrq"] or unlaunched_id("hrf", row, *fields)
        builder.add(
            run_id=run_id,
            tokens=measured_tokens.get(run_id),
            suite=row["category"],
            task=row["task"],
            attempt=row["attempt"],
            config=descriptor(row["cls"]),
            model_label=row["model"],
            verdict=row["verdict"],
            score=row["score"],
            excluded=SOURCE_EXCLUDED_TAG if row["lrq"] in HRF_SOURCE_EXCLUDED else None,
        )
    return builder.document(
        id="hrf-calibration",
        date="2026-10-07",
        description=(
            "HRF calibration: hard-review and hard-fix suites on five harness x model "
            "combinations (no Claude rows: provider quota was exhausted). Rows the report "
            "excluded through its infrastructure list carry infra:source_infra_list."
        ),
        evidence=f"{path.name} (sanitized per-attempt rows; no submissions or hidden cases)",
    )


def _matrix_rows(
    builder: Builder,
    runs: list[dict[str, Any]],
    suite: str,
    measured_tokens: dict[str, dict[str, int]] | None = None,
    **extra: str,
) -> None:
    measured_tokens = measured_tokens or {}
    for run in runs:
        builder.add(
            run_id=run["lrq_id"],
            tokens=measured_tokens.get(run["lrq_id"]),
            suite=suite,
            task=run["task"],
            attempt=None,
            config=descriptor(run["worker_class"], **extra),
            model_label=run["route"],
            verdict=run["verdict"],
            score=None,
            excluded=None,
        )


def import_ossharn(
    path: Path,
    table: leaderboard.PriceTable,
    measured_tokens: dict[str, dict[str, int]] | None = None,
) -> dict[str, Any]:
    raw = _load(path)
    builder = Builder(table)
    _matrix_rows(builder, raw["runs"], raw["suite"], measured_tokens)
    for rerun in raw["reruns"]:
        # The rerun ran behind the KIMIEMPTY-01 proxy fix: a different harness
        # configuration, so it is never pooled with the original cell.
        _matrix_rows(
            builder,
            rerun["runs"],
            raw["suite"],
            measured_tokens,
            proxy_fix="KIMIEMPTY-01",
        )
    return builder.document(
        id="ossharn-04-coding-matrix",
        date="2026-09-29",
        description=(
            "Open-weight breadth: the coding suite (7 tasks, n=1 per cell) in four "
            "open-weight harness configurations x six hosted routes, plus the post-fix rerun "
            "of codex x moonshot/kimi-k3 under its own configuration hash. Verifiers stop at "
            "the first wrong field and record no partial-credit score."
        ),
        evidence=f"{path.name} (cell summaries and ledger-sourced per-run verdicts)",
    )


def import_omt(
    path: Path,
    table: leaderboard.PriceTable,
    measured_tokens: dict[str, dict[str, int]] | None = None,
) -> dict[str, Any]:
    raw = _load(path)
    builder = Builder(table)
    _matrix_rows(builder, raw["runs"], raw["suite"], measured_tokens)
    return builder.document(
        id="omt-08-local-coding",
        date="2026-09-30",
        description=(
            "Local model: the coding suite (12 tasks, n=1) on a self-hosted "
            "Qwen3-Coder-Next 80B (6-bit) in the four open-weight harness configurations, "
            "after the local backend's tool-call fixes (OMBPARSE-01)."
        ),
        evidence=f"{path.name} (per-run verdicts; the superseded first run is not included)",
    )


def import_eval_bench(
    path: Path, table: leaderboard.PriceTable, existing_run_ids: set[str]
) -> tuple[dict[str, Any], int, int]:
    """Return the document, already-published count and unrecorded-version count."""
    return _import_eval_bench(
        path.name, _eval_bench_export(path), table, existing_run_ids
    )


def _eval_bench_export(path: Path) -> dict[str, Any]:
    raw = _load(path)
    if raw["schema"] != "eval-bench-evidence/v2":
        raise SourceError("expected eval-bench-evidence/v2")
    for row in raw["rows"]:
        if not isinstance(row.get("windowLimited", False), bool):
            raise SourceError(f"{row['task']}: windowLimited must be a boolean")
        if (
            raw.get("generatedAt") == "2026-12-13"
            and row["task"] == "coding-toc-large-output"
            and row["taskVersion"] == 3
            and row["excludedBecause"] == "pre-TOCMARKER-01"
        ):
            # EVAL-14 held these attempts while the benchmark counted version 2.
            row["excludedBecause"] = "pre-TOCVERSIONPIN-01"
    return raw


def _add_eval_bench_row(builder: Builder, row: dict[str, Any]) -> None:
    tokens = row["tokens"] or {}
    builder.add(
        run_id=row["runId"],
        suite=row["category"],
        task=row["task"],
        task_version=row["taskVersion"],
        attempt=row["attempt"],
        config=descriptor(row["cls"]),
        model_label=row["model"],
        reasoning_level=row["reasoningLevel"],
        verdict=row["verdict"],
        score=row["score"],
        tokens={
            "input": tokens.get("freshInput"),
            "cache": tokens.get("cacheRead"),
            "output": tokens.get("output"),
        },
        wall_seconds=row["wallSeconds"],
        excluded=row["excludedBecause"],
        checks=row.get("checks"),
        window_limited=row.get("windowLimited"),
    )


def _import_eval_bench(
    name: str,
    raw: dict[str, Any],
    table: leaderboard.PriceTable,
    existing_run_ids: set[str],
) -> tuple[dict[str, Any], int, int]:
    builder = Builder(table)
    already_published = version_unrecorded = 0
    for row in raw["rows"]:
        if row["runId"] in existing_run_ids:
            already_published += 1
            continue
        if row["excludedBecause"] == "version-unrecorded":
            version_unrecorded += 1
            continue
        _add_eval_bench_row(builder, row)
    document = builder.document(
        id="eval-bench",
        date=raw["generatedAt"],
        description="Per-attempt eval-bench gradings with task versions, measured tokens and wall time.",
        evidence=f"{name} (sanitized per-attempt rows; no submissions or hidden cases)",
    )
    return document, already_published, version_unrecorded


# The published per-attempt export is registered after the four legacy sources.
# build() handles its skip counts, deduplication and separate price table.
SOURCES = (
    ("REPORT-rfd-calibration-2026-10-06.raw.json", import_rfd),
    ("REPORT-hrf-calibration-2026-10-07.raw.json", import_hrf),
    ("REPORT-ossharn-04-gym-matrix-2026-09-29.raw.json", import_ossharn),
    ("REPORT-omt-08-local-80b-gym-rows-2026-09-30.raw.json", import_omt),
    ("REPORT-eval-bench-2026-10-29.raw.json.gz", import_eval_bench),
    ("REPORT-eval-bench-2026-11-18.raw.json.gz", import_eval_bench),
    ("REPORT-eval-bench-2026-11-22.raw.json.gz", import_eval_bench),
    ("REPORT-eval-bench-2026-12-13.raw.json.gz", import_eval_bench),
    ("REPORT-eval-bench-2026-12-20.raw.json.gz", import_eval_bench),
)


def _registered_exports(reports: Path) -> list[tuple[str, dict[str, Any]]]:
    return [
        (Path(name).name, _eval_bench_export(reports / name))
        for name, importer in SOURCES
        if importer is import_eval_bench
    ]


@dataclass
class _ExportedGrading:
    latest: dict[str, Any]
    regrade: dict[str, Any] | None = None
    window_limited: bool | None = None


def _latest_gradings(exports: Iterable[dict[str, Any]]) -> dict[str, _ExportedGrading]:
    """Resolve verdict changes and flag updates in chronological export order."""
    latest: dict[str, _ExportedGrading] = {}
    for export in sorted(exports, key=lambda raw: raw["generatedAt"]):
        for row in export["rows"]:
            if row["excludedBecause"] == "version-unrecorded":
                continue
            grading = latest.setdefault(row["runId"], _ExportedGrading(row))
            if grading.latest["verdict"] != row["verdict"]:
                # Same-verdict exports can update flags without replacing the grade.
                grading.regrade = row
            grading.latest = row
            grading.window_limited = row.get("windowLimited", grading.window_limited)
    return latest


def grading_mismatches(
    reports: Path, documents: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """Compare published eval-bench verdicts and grading flags with the export."""
    exports = (
        [raw for _, raw in _registered_exports(reports)]
        if reports.is_dir()
        else [_eval_bench_export(reports)]
    )
    latest = _latest_gradings(exports)
    mismatches = []
    for name, document in documents.items():
        if document["id"] != "eval-bench":
            continue
        for record in document["records"]:
            run_id = record["run_id"]
            grading = latest.get(run_id)
            if grading is None:
                continue
            row = grading.latest
            window_limited = record.get("windowLimited", False)
            fields = {
                "verdict": (record["verdict"], row["verdict"]),
                "excludedBecause": (
                    record["excludedBecause"],
                    excluded_because(row["verdict"], row["excludedBecause"]),
                ),
                "windowLimited": (
                    window_limited,
                    window_limited
                    if grading.window_limited is None
                    else grading.window_limited,
                ),
            }
            for field, (published, incoming) in fields.items():
                if published != incoming:
                    mismatches.append(
                        f"{name}: {run_id}: published {field} {published}, "
                        f"export {field} {incoming}"
                    )
    return mismatches


def legacy_token_measurements(
    exports: Iterable[dict[str, Any]],
) -> dict[str, dict[str, int]]:
    """Keep the first complete measurement per run in export registration order."""
    measured: dict[str, dict[str, int]] = {}
    for raw in exports:
        for row in raw["rows"]:
            tokens = row["tokens"] or {}
            counts = {
                "input": tokens.get("freshInput"),
                "cache": tokens.get("cacheRead"),
                "output": tokens.get("output"),
            }
            if all(value is not None for value in counts.values()):
                measured.setdefault(row["runId"], counts)
    return measured


def _result_name(document: Mapping[str, Any]) -> str:
    name = f"{document['date']}-{document['id']}.json"
    return name + ".gz" if document["id"] == "eval-bench" else name


def _refresh_gradings(
    name: str,
    draft: dict[str, Any],
    stored: dict[str, Any],
    latest: dict[str, _ExportedGrading],
    table: leaderboard.PriceTable,
) -> set[str]:
    """Keep run ownership and apply regrades and flags to fresh or published runs."""
    records = {
        record["run_id"]: record
        for document in (draft, stored)
        for record in document["records"]
    }
    configs = {**stored["harness_configs"], **draft["harness_configs"]}
    builder = Builder(table)
    regraded = set()
    for run_id, prior in records.items():
        grading = latest.get(run_id)
        if grading is None:
            continue
        incoming = grading.latest
        current = prior.copy()
        replacement = grading.regrade
        if replacement is None and prior["verdict"] != incoming["verdict"]:
            replacement = incoming
        if replacement is not None:
            _add_eval_bench_row(builder, replacement)
            current = builder.records.pop()
            # Compare grading independently of flags and publication metadata.
            # Cost is derived from tokens and recomputed below at the pinned rate.
            current["excludedBecause"] = prior["excludedBecause"]
            current.pop("windowLimited", None)
            for key in ("cost", "paddock_commit", "entry", "track", "windowLimited"):
                if key in prior:
                    current[key] = prior[key]
            if current != prior:
                regraded.add(run_id)
                print(
                    f"{name}: replaced regraded run {run_id} "
                    f"({prior['verdict']} -> {current['verdict']})",
                    file=sys.stderr,
                )
        current["excludedBecause"] = excluded_because(
            current["verdict"], incoming["excludedBecause"]
        )
        if (
            grading.window_limited is not None
            and grading.window_limited != current.get("windowLimited", False)
        ):
            current["windowLimited"] = grading.window_limited
        records[run_id] = current
    # Every cost follows the document's pinned table. Validation already requires a
    # published cost to equal its table's, so this changes nothing while the pin
    # stays; a pin moved to a newer table (a changelog pricing entry) prices the
    # runs that table newly lists.
    for run_id, record in records.items():
        cost = leaderboard.price_cost(
            record["tokens"], record["model"]["provider_id"], table
        )
        if record["cost"] != cost:
            records[run_id] = {**record, "cost": cost}
    configs.update(builder.configs)
    used = {record["harness"]["config_hash"] for record in records.values()}
    draft["harness_configs"] = {key: configs[key] for key in sorted(used)}
    draft["records"] = sorted(records.values(), key=lambda record: record["run_id"])
    return regraded


def _prune_checks(results: Path, name: str, regraded: set[str]) -> dict[str, str]:
    """A replaced grading cannot borrow checks from its old companion."""
    stem = name.removesuffix(".gz").removesuffix(".json")
    for suffix in (".checks.json.gz", ".checks.json"):
        path = results / (stem + suffix)
        if path.is_file():
            companion = _load(path)
            original = companion["runs"]
            companion["runs"] = [
                run for run in original if run["run_id"] not in regraded
            ]
            if companion["runs"] != original:
                return {
                    path.name: json.dumps(companion, sort_keys=True, indent=2) + "\n"
                }
            break
    return {}


def build(reports: Path, results: Path) -> dict[str, str]:
    """``{file name: text}`` for every imported document."""
    published = {path.name: _load(path) for path in leaderboard.result_paths(results)}
    owners = {name.removesuffix(".gz"): name for name in published}
    tables: dict[str, leaderboard.PriceTable] = {}

    def price_table(date: str) -> leaderboard.PriceTable:
        if date not in tables:
            raw = _load(results / "prices" / f"{date}.json")
            tables[date] = leaderboard.PriceTable(
                raw["date"], raw["models"], raw["note"]
            )
        return tables[date]

    exports = _registered_exports(reports)
    measured_tokens = legacy_token_measurements(raw for _, raw in exports)
    documents = {}
    for name, importer in SOURCES:
        if importer is not import_eval_bench:
            document = importer(
                reports / name, price_table(PRICE_TABLE), measured_tokens
            )
            documents[_result_name(document)] = document

    existing_run_ids = {
        record["run_id"]
        for document in (*published.values(), *documents.values())
        for record in document["records"]
    }
    for name, raw in exports:
        logical_name = f"{raw['generatedAt']}-eval-bench.json"
        target = logical_name + ".gz"
        owner = published.get(owners.get(logical_name), {})
        own_ids = {record["run_id"] for record in owner.get("records", [])}
        draft = documents.get(target)
        if draft is not None:
            own_ids.difference_update(record["run_id"] for record in draft["records"])
            table = price_table(draft["price_table"])
        else:
            table = price_table(
                EVAL_BENCH_PRICE_TABLES.get(name, EVAL_BENCH_PRICE_TABLE)
            )
        document, skipped, unrecorded = _import_eval_bench(
            name, raw, table, existing_run_ids - own_ids
        )
        if document["records"]:
            if draft is None:
                documents[target] = document
            else:
                draft["records"].extend(document["records"])
                draft["harness_configs"].update(document["harness_configs"])
        existing_run_ids.update(record["run_id"] for record in document["records"])
        print(
            f"{name}: skipped {skipped} already-published and "
            f"{unrecorded} version-unrecorded rows",
            file=sys.stderr,
        )

    latest = _latest_gradings(raw for _, raw in exports)
    files = {}
    # Legacy reports own their gradings and configs. Exports only supply tokens.
    targets = {
        name: name
        for name, document in documents.items()
        if document["id"] == "eval-bench"
    }
    for name, stored in published.items():
        if stored["id"] == "eval-bench":
            canonical = _result_name(stored)
            if canonical in documents:
                targets[canonical] = name
            elif any(record["run_id"] in latest for record in stored["records"]):
                targets[name] = name
    for target, name in targets.items():
        stored = published.get(name, {"records": [], "harness_configs": {}})
        draft = documents.get(target)
        if draft is None:
            draft = stored.copy()
        regraded = _refresh_gradings(
            target, draft, stored, latest, price_table(draft["price_table"])
        )
        if name in published and regraded:
            files.update(_prune_checks(results, name, regraded))
        if draft != stored:
            documents[target] = draft

    changelog = results / "meta" / "changelog.json"
    tags = (
        {
            entry["excludes"]
            for entry in _load(changelog)["entries"]
            if entry["excludes"]
        }
        if changelog.exists()
        else set()
    )
    for name, document in documents.items():
        errors = leaderboard.validate_document(
            name, document, price_tables=tables, exclusion_tags=tags
        )
        if errors:
            raise SourceError("\n".join(errors))
        files[name] = leaderboard.render_document(document)
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--reports", type=Path, help="the reports directory")
    parser.add_argument("--results", type=Path, default=leaderboard.DEFAULT_RESULTS)
    parser.add_argument("--check", action="store_true", help="fail if results/ differs")
    parser.add_argument(
        "--checks-source", type=Path, help="export supplying checks only"
    )
    parser.add_argument(
        "--checks-document",
        help="published results filename to enrich with a companion",
    )
    args = parser.parse_args(argv)
    if bool(args.checks_source) != bool(args.checks_document):
        parser.error("--checks-source and --checks-document must be used together")
    if not args.checks_source and not args.reports:
        parser.error("--reports is required unless writing a checks companion")
    try:
        if args.checks_source:
            if Path(args.checks_document).name != args.checks_document:
                raise SourceError("--checks-document must be a results filename")
            files = build_checks(
                args.checks_source, args.results / args.checks_document
            )
        else:
            files = build(args.reports, args.results)
    except (OSError, ValueError) as exc:
        print(f"cannot import results: {exc}", file=sys.stderr)
        return 1
    if args.check:
        stale = [
            name
            for name, text in files.items()
            if not (args.results / name).is_file()
            or _differs(args.results / name, text)
        ]
        if stale:
            print(
                "results/ differs from the import: " + ", ".join(stale), file=sys.stderr
            )
            return 1
        print("results/ matches the import")
        return 0
    for name, text in files.items():
        path = args.results / name
        leaderboard.write_document_text(path, text)
        sibling = (
            path.with_suffix("")
            if name.endswith(".gz")
            else path.with_name(name + ".gz")
        )
        sibling.unlink(missing_ok=True)
    print("Imported: " + ", ".join(sorted(files)))
    return 0


def build_checks(source: Path, path: Path) -> dict[str, str]:
    """Import only checks for this document's already-published gradings."""
    raw = _load(source)
    if raw["schema"] != "eval-bench-evidence/v2":
        raise SourceError("expected eval-bench-evidence/v2")
    document = _load(path)
    candidates: dict[tuple, list] = {}
    for row in raw["rows"]:
        run = {
            "run_id": row["runId"],
            "task": row["task"],
            "task_version": row["taskVersion"],
            "attempt": row["attempt"],
            "checks": row.get("checks"),
        }
        candidates.setdefault(leaderboard.check_identity(run), []).append(run)
    runs = []
    for record in document["records"]:
        matches = [
            run
            for run in candidates.get(leaderboard.check_identity(record), [])
            if leaderboard.matching_checks(record, run)
        ]
        # Contradictory source gradings must never choose checks by row order.
        if matches and all(run == matches[0] for run in matches):
            runs.append(matches[0])
    runs.sort(key=lambda run: (run["task"], run["run_id"], run["attempt"] or 0))
    companion = {"schema": 1, "document": document["id"], "runs": runs}
    name = path.name.removesuffix(".gz").removesuffix(".json") + ".checks.json.gz"
    print(
        f"Matched {len(runs)} runs across {len({run['task'] for run in runs})} races",
        file=sys.stderr,
    )
    return {name: json.dumps(companion, sort_keys=True, indent=2) + "\n"}


def _differs(path: Path, text: str) -> bool:
    try:
        return leaderboard.read_document_text(path) != text
    except (OSError, ValueError):
        return True


if __name__ == "__main__":
    sys.exit(main())
