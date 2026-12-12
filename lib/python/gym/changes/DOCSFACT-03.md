The docs verifier runs its deterministic checks first. When every failed
required check names a fact, the host can appeal those misses. An appeal needs
unanimous agreement from judges representing at least two vendors. Each judge
must quote the document verbatim after whitespace normalization, and the quote
must satisfy the length limit and avoid the fact's reject patterns. The grader
records the judgments and marks accepted checks with `accepted by fact judges`.

Hosts provide judges through `HostServices.fact_judges()`. Standalone hosts
can set `fact_judges = ["judge-one", "judge-two"]` in their Paddock TOML config.
Each name selects an installed zero-argument factory in the
`paddock.fact_judges` entry point group. Adapters use `build_judge_prompt` and
request deterministic inference (temperature 0). Each judge ID identifies its
configuration so changes to a judge can use a fresh cache key.

The host data directory contains `fact-judgments.jsonl`, an append-only cache of
judge responses keyed by the task, fact, statement, document, prompt version
and judge IDs. Responses may include excerpts from submitted documents. The
grader rechecks quotes on cache hits.

`paddock regrade TASK DOCUMENT` applies the current docs grader to a saved
submission and prints its JSON result. `python3 scripts/fact_judge_calibration.py
CORPUS` measures appeals against local JSON-lines records with `task`,
`task_version`, `fact`, `document` and a boolean `expected` field. `expected`
labels whether the appeal should upgrade the fact. Calibration reports
disagreements and exits with status 1 if any fact is upgraded incorrectly.
