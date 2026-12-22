"""Version 1 of the portable worker/Paddock token accounting contract."""

import json
from collections.abc import Mapping
from typing import Any

VERSION = 1
FIELDS = ("input", "cacheRead", "cacheWrite", "output", "reasoning")
COLUMNS = dict(
    zip(
        FIELDS,
        (
            f"token_usage_{key}"
            for key in ("input", "cache_read", "cache_write", "output", "reasoning")
        ),
        strict=True,
    )
)
USAGE_COLUMNS = (*COLUMNS.values(), "token_usage_source", "token_usage_by_model_json")
_CLAUDE_EXEC = {"claude-code", "hammer-claude", "claude-responder", "sre-claude"}


def normalize_usage(row: Mapping[str, Any]) -> dict[str, Any]:
    """Read one run using its capture convention, retaining the raw evidence."""
    raw = {key: row.get(column) for key, column in COLUMNS.items()}
    source = row.get("token_usage_source")
    breakdown = row.get("token_usage_by_model_json")
    result = {
        "version": VERSION,
        "source": source,
        "raw": raw,
        "rawByModel": breakdown,
        "tokens": None,
        "basis": None,
        "reason": None,
        "expectedTotal": None,
    }

    def unknown(reason: str) -> dict[str, Any]:
        return {**result, "reason": reason}

    if row.get("usage_partial") is True:
        return unknown("partial_usage")

    stamp = str(source or "").removesuffix("+pricing-table-synthetic")
    worker = str(row.get("worker_kind") or "").lower()
    if stamp == "codex-exec-json" and (not worker or "claude" in worker):
        return unknown("ambiguous_exec_source")
    if stamp == "no-llm-deterministic-runner":
        if breakdown not in (None, {}, "{}") or any(
            value is not None and (type(value) is not int or value != 0) for value in raw.values()
        ):
            return unknown("inconsistent_proven_zero")
        return {
            **result,
            "basis": "proven_zero",
            "expectedTotal": 0,
            "tokens": dict.fromkeys(("fresh_input", "cache_read", "output"), 0),
        }
    exclusive = stamp.removesuffix("-exec-json") in _CLAUDE_EXEC and stamp.endswith("-exec-json")
    if not exclusive and stamp not in {"session-ledger", "codex-exec-json", "paddock-inclusive-v1"}:
        return unknown("unknown_source" if source else "missing_source")

    def valid(value: Any) -> bool:
        return type(value) is int and value >= 0

    if any(value is not None and not valid(value) for value in raw.values()):
        return unknown("invalid_counter")
    if isinstance(breakdown, str):
        try:
            breakdown = json.loads(breakdown)
        except ValueError:
            return unknown("invalid_model_breakdown")
    if breakdown is not None and not isinstance(breakdown, dict):
        return unknown("invalid_model_breakdown")

    # The capture writers emit all model buckets plus any untagged residual
    # in `unknown`. Output-only and pricing-only breakdowns are annotations.
    if breakdown:
        buckets = []
        for bucket in breakdown.values():
            if not isinstance(bucket, dict):
                return unknown("invalid_model_breakdown")
            counters = dict(bucket)
            for field in ("cacheRead", "cacheWrite"):
                alias = COLUMNS[field].removeprefix("token_usage_")
                if alias in bucket:
                    if field in bucket and bucket[field] != bucket[alias]:
                        return unknown("invalid_model_breakdown")
                    counters[field] = bucket[alias]
            if any(
                counters.get(field) is not None and not valid(counters[field]) for field in FIELDS
            ):
                return unknown("invalid_counter")
            buckets.append(counters)
    else:
        buckets = []
    counts = raw
    basis = "aggregate"
    if buckets and all(
        all(bucket.get(field) is not None for field in FIELDS[:4]) for bucket in buckets
    ):
        counts = {field: sum(bucket[field] for bucket in buckets) for field in FIELDS[:4]}
        reasoning = [bucket.get("reasoning") for bucket in buckets]
        counts["reasoning"] = sum(reasoning) if None not in reasoning else raw["reasoning"]
        if any(raw[field] is not None and raw[field] != counts[field] for field in FIELDS):
            return unknown("model_aggregate_mismatch")
        basis = "models"

    inp, reads, writes, output, reasoning = (counts[field] for field in FIELDS)
    # Codex's exec protocol has no required cache-write counter. Recorded
    # writes are a breakout of input. Paddock and transcript reads follow the
    # same inclusive arithmetic, with writes optional provenance.
    if None in (inp, reads, output) or (exclusive and writes is None):
        return unknown("missing_counter")
    if (not exclusive and reads + (writes or 0) > inp) or (reasoning or 0) > output:
        return unknown("inconsistent_counters")
    fresh = inp + writes if exclusive else inp - reads
    expected = inp + output
    if exclusive:
        expected += reads + writes
    return {
        **result,
        "basis": basis,
        "expectedTotal": expected,
        "tokens": {"fresh_input": fresh, "cache_read": reads, "output": output},
    }
