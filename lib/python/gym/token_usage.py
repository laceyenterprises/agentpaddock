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


def _is_partial(flag: Any) -> bool:
    return flag is True or (type(flag) is int and flag == 1)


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

    if _is_partial(row.get("usage_partial")):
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
    if not exclusive and stamp not in {
        "session-ledger",
        "codex-exec-json",
        "paddock-inclusive-v1",
        "grok-session-usage",
    }:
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
            # Native Grok capture carries incomplete session evidence into
            # the model buckets, including the fallback `unknown` bucket.
            if stamp == "grok-session-usage" and (
                _is_partial(bucket.get("usageIsIncomplete"))
                or bucket.get("costUnknownReason") == "usage-incomplete"
            ):
                return unknown("partial_usage")
            counters = dict(bucket)
            for field in ("cacheRead", "cacheWrite"):
                alias = COLUMNS[field].removeprefix("token_usage_")
                if alias in bucket:
                    if any(
                        bucket.get(key) is not None and not valid(bucket[key])
                        for key in (field, alias)
                    ):
                        return unknown("invalid_counter")
                    if field in bucket and bucket[field] != bucket[alias]:
                        return unknown("invalid_model_breakdown")
                    counters[field] = bucket[alias]
            if any(
                counters.get(field) is not None and not valid(counters[field]) for field in FIELDS
            ):
                return unknown("invalid_counter")
            output = counters.get("output")
            if output is not None and (counters.get("reasoning") or 0) > output:
                return unknown("inconsistent_counters")
            inp = counters.get("input")
            cached = (counters.get("cacheRead") or 0) + (counters.get("cacheWrite") or 0)
            if not exclusive and inp is not None and cached > inp:
                return unknown("inconsistent_counters")
            buckets.append(counters)
    else:
        buckets = []
    counts = raw
    basis = "aggregate"
    required = FIELDS[:4] if exclusive else ("input", "cacheRead", "output")
    complete = bool(buckets) and all(
        all(bucket.get(field) is not None for field in required) for bucket in buckets
    )
    reasoning = [bucket.get("reasoning") for bucket in buckets]
    known_reasoning = sum(value for value in reasoning if value is not None)
    if (
        (not complete or None in reasoning)
        and raw["reasoning"] is not None
        and known_reasoning > raw["reasoning"]
    ):
        return unknown("inconsistent_counters")
    if complete:
        counts = {field: sum(bucket[field] for bucket in buckets) for field in required}
        if not exclusive:
            writes = [bucket.get("cacheWrite") for bucket in buckets]
            known_writes = sum(value for value in writes if value is not None)
            if (
                None in writes
                and raw["cacheWrite"] is not None
                and known_writes > raw["cacheWrite"]
            ):
                return unknown("inconsistent_counters")
            counts["cacheWrite"] = raw["cacheWrite"] if None in writes else known_writes
        counts["reasoning"] = raw["reasoning"] if None in reasoning else known_reasoning
        if any(raw[field] is not None and raw[field] != counts[field] for field in FIELDS):
            return unknown("model_aggregate_mismatch")
        basis = "models"

    inp, reads, writes, output, reasoning = (counts[field] for field in FIELDS)
    # Codex's exec protocol has no required cache-write counter. Recorded
    # writes are a breakout of input. Paddock and transcript reads follow the
    # same inclusive arithmetic, with writes optional provenance.
    # The native Grok collector (cwp_dispatch.grok_usage) maps inputTokens
    # and outputTokens directly. Input includes both cache counters, and
    # output includes reasoning.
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
