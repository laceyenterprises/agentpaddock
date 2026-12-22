# Research suite

Select `research` explicitly to benchmark a structured research brief. Each
claim carries a pinned citation URL. The initial tasks use public Git and SLSA
documentation. The standalone runner uses local snapshot replay and checks the
excerpt hashes. A host can verify those fixed excerpts over HTTPS before passing
them to the solver. The run record sets `publicSources` only after matching the
host's verification to the task's expected hashes and request count.

Run-start snapshots pin public excerpts and hidden grading inputs together.
Two judges from separate vendors check citation entailment and then weighted
key-fact coverage across the claims each judge found supported. Both must reach
at least 70% recall and at most 25% unsupported claims. A split verdict remains
indeterminate, with both label sets and available usage retained. An adapter
exception or malformed verdict gets one retry. An invalid supporting quote ends
grading with `research_judge_quote_rejected`. A submitted brief follows the same
validation and grading path even if the host reports an unclean completion.
Integrity markers in the transcript, control rows or harness calls put the
grade in `integrity_hold` and preserve the underlying verdict for review.

## Task manifest

Research uses the built-in grader. Omit `[verifier]` and declare the fixed
research profile, input paths and result schema.

```toml
id = "research-example"
task_version = 1
suite = "research"

[about]
what = "Write a brief using the supplied public excerpt."
hard = "Support each claim with evidence from the excerpt."

[research]
profile = "metered-web"
sources = "sources.json"
rubric = "hidden/rubric.json"
oracle = "hidden/oracle.json"

[result_schema.claims]
type = "list"
max_items = 8

[result_schema.claims.items]
text = { type = "string" }
citation_url = { type = "string" }
```

Each claim's `text` must contain 1 to 400 characters. `citation_url` is a
pinned URL from `sources.json`, or an empty string for an unsupported claim.
Keep rubric weights and oracle statements in `hidden/` so they stay in the
grading workspace.
