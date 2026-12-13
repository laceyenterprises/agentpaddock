The docs verifier runs its deterministic checks first. When every failed
required check names a fact, the host can appeal those misses. An appeal needs
unanimous agreement from judges representing at least two vendors. Each judge
must quote the document verbatim after whitespace normalization, and the quote
must satisfy the length limit and avoid the fact's reject patterns. The grader
records the judgments and marks accepted checks with `accepted by fact judges`.
Vendor identity comes from the adapters' declarations. Operators must
configure judges that actually use independent vendors.

Hosts provide judges through `HostServices.fact_judges()`. Standalone hosts
can set `fact_judges = ["judge-one", "judge-two"]` in their Paddock TOML config.
Each name selects an installed zero-argument factory in the
`paddock.fact_judges` entry point group. Adapters use `build_judge_prompt` and
request deterministic inference (temperature 0). Each judge ID identifies its
configuration so changes to a judge can use a fresh cache key.
Docs grades on a host with judges record sorted judge IDs and the prompt
version in `execution_provenance.fact_judges`, including when no appeal runs.
Hosts without judges keep the prior JSON. If loading judges fails, the grader
logs a warning and sets `load_failed` there before continuing with deterministic
grading.

The host data directory contains `fact-judgments.jsonl`, an append-only cache of
judge responses keyed by the task, fact, statement, document, prompt version
and judge IDs. Responses may include excerpts from submitted documents. The
grader caches only complete judge responses and rechecks quotes on cache hits.
Failed calls, calls exceeding the 30-second deadline, and invalid responses
appear in the current grade's evidence and can be retried on the next grade
or regrade. While a timed-out call is still running, the process skips new
requests with the same judge ID and vendor, including through a freshly loaded
adapter. Evidence records those skips separately from timeouts. Legacy cache
entries containing synthesized failures are skipped. Lookups scan the file.
To rotate it, stop grading and calibration processes and move the cache out of
the host data directory. The next appeal with complete responses creates a new
cache.

`paddock regrade TASK DOCUMENT` applies the current docs grader to a saved
submission and prints its JSON result. Status 0 means the submission passed.
Status 1 covers both a non-passing grade and an invocation error. A completed
grade prints JSON. `python3 scripts/fact_judge_calibration.py
CORPUS` measures appeals against local JSON-lines records with `task`,
`task_version`, `fact`, `document` and a boolean `expected` field. `expected`
labels whether the appeal should upgrade the fact. Calibration requires
identified judges from at least two vendors and exits with status 2 when
the judge set fails that requirement. It reports disagreements and exits
with status 1 if any fact is upgraded incorrectly.
