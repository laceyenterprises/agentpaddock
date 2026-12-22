import json

import pytest
from conftest import FIXTURES_DIR

from gym import metrics
from gym.token_usage import normalize_usage

CODEX_RUN = {
    "worker_kind": "codex",
    "token_usage_source": "codex-exec-json",
    "token_usage_input": 110,
    "token_usage_cache_read": 65,
    "token_usage_output": 20,
}
CODEX_TOKENS = {"fresh_input": 45, "cache_read": 65, "output": 20}


def test_token_usage_contract():
    cases = json.loads((FIXTURES_DIR / "token-usage-v1.json").read_text())
    for case in cases:
        measurement = metrics.launch_metrics([case["row"]])["normalized_token_usage"]
        usage = measurement["runs"][0]
        assert (measurement["tokens"], usage["reason"]) == (
            case["tokens"],
            case["reason"],
        ), case["id"]
        assert usage["raw"]["input"] == case["row"].get("token_usage_input")

    inclusive, exclusive = (metrics.launch_metrics([case["row"]]) for case in cases[:2])
    combined = metrics.combine_launch_metrics([inclusive, exclusive])[
        "normalized_token_usage"
    ]
    assert combined["tokens"] == {"fresh_input": 90, "cache_read": 130, "output": 40}
    assert (
        metrics.combine_launch_metrics([inclusive, None])["normalized_token_usage"][
            "tokens"
        ]
        is None
    )


@pytest.mark.parametrize(
    ("worker_class", "worker_kind", "reason"),
    [
        ("codex", None, None),
        ("codex", "", None),
        ("hammer-claude", "codex", "ambiguous_exec_source"),
        (None, "codex", None),
    ],
)
def test_launch_worker_class_takes_precedence(worker_class, worker_kind, reason):
    run = {**CODEX_RUN, "worker_kind": worker_kind}
    usage = metrics.launch_metrics([run], worker_class=worker_class)[
        "normalized_token_usage"
    ]
    assert usage["runs"][0]["reason"] == reason
    assert usage["tokens"] == (None if reason else CODEX_TOKENS)


def test_combining_partial_retries_preserves_unknown_total():
    measurement = metrics.launch_metrics([CODEX_RUN])
    partial = metrics.combine_launch_metrics([measurement, None])
    combined = metrics.combine_launch_metrics([partial, measurement])
    flat = metrics.combine_launch_metrics([measurement, None, measurement])
    assert combined["normalized_token_usage"] == flat["normalized_token_usage"]
    assert combined["normalized_token_usage"]["tokens"] is None
    assert combined["normalized_token_usage"]["normalized_runs"] == 2


@pytest.mark.parametrize("payload", [None, {"runs": None, "tokens": None}])
def test_combining_retries_accepts_null_usage(payload):
    measurement = metrics.launch_metrics([CODEX_RUN])
    unmeasured = {**measurement, "normalized_token_usage": payload}
    usage = metrics.combine_launch_metrics([unmeasured, measurement])[
        "normalized_token_usage"
    ]
    assert usage["tokens"] is None
    assert usage["runs"] == measurement["normalized_token_usage"]["runs"]


@pytest.mark.parametrize(
    ("flag", "reason"),
    [(True, "partial_usage"), (1, "partial_usage"), (0, None), ("false", None)],
)
def test_partial_usage_flag(flag, reason):
    assert normalize_usage({**CODEX_RUN, "usage_partial": flag})["reason"] == reason


def test_inclusive_models_without_cache_writes():
    breakdown = {"model": {"input": 110, "cache_read": 65, "output": 20}}
    row = {
        "worker_kind": "codex",
        "token_usage_source": "codex-exec-json",
        "token_usage_by_model_json": json.dumps(breakdown),
    }
    usage = normalize_usage(row)
    assert usage["tokens"] == CODEX_TOKENS
    assert usage["basis"] == "models"
    assert (
        normalize_usage({**row, "token_usage_output": 21})["reason"]
        == "model_aggregate_mismatch"
    )
    assert normalize_usage({**row, "token_usage_source": "claude-code-exec-json"})[
        "reason"
    ] == ("missing_counter")


@pytest.mark.parametrize("invalid", [True, 1.0])
def test_equal_alias_does_not_hide_invalid_counter(invalid):
    for canonical, alias in (
        ("cacheRead", "cache_read"),
        ("cacheWrite", "cache_write"),
    ):
        for counters in (
            {canonical: invalid, alias: 1},
            {canonical: 1, alias: invalid},
        ):
            row = {**CODEX_RUN, "token_usage_by_model_json": {"model": counters}}
            assert normalize_usage(row)["reason"] == "invalid_counter"


@pytest.mark.parametrize(
    ("counters", "reasoning"),
    [
        ({"output": 2, "reasoning": 3}, 4),
        ({"output": 4, "reasoning": 3}, 2),
        ({"input": 2, "cacheRead": 2, "cacheWrite": 1}, 4),
    ],
)
def test_inconsistent_model_counters_in_partial_breakdown(counters, reasoning):
    row = {
        **CODEX_RUN,
        "token_usage_reasoning": reasoning,
        "token_usage_by_model_json": {"model": counters, "other": {"output": 10}},
    }
    assert normalize_usage(row)["reason"] == "inconsistent_counters"
