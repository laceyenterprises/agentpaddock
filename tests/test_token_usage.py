import json

from conftest import FIXTURES_DIR
from gym import metrics


def test_token_usage_contract():
    cases = json.loads((FIXTURES_DIR / "token-usage-v1.json").read_text())
    for case in cases:
        measurement = metrics.launch_metrics([case["row"]])["normalized_token_usage"]
        usage = measurement["runs"][0]
        assert (measurement["tokens"], usage["reason"]) == (case["tokens"], case["reason"]), case[
            "id"
        ]
        assert usage["raw"]["input"] == case["row"].get("token_usage_input")

    inclusive, exclusive = (metrics.launch_metrics([case["row"]]) for case in cases[:2])
    combined = metrics.combine_launch_metrics([inclusive, exclusive])["normalized_token_usage"]
    assert combined["tokens"] == {"fresh_input": 90, "cache_read": 130, "output": 40}
    assert (
        metrics.combine_launch_metrics([inclusive, None])["normalized_token_usage"]["tokens"]
        is None
    )
