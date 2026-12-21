Review `change.diff` using `pr.md` and the staged post-change files. Report actionable findings with a specific trigger and consequence. Classify each finding and mark whether it blocks the change. An empty list is valid for a correct change. Run `python3 -m unittest test_visible` to exercise the smoke examples. Leave the reviewed files unchanged.

Write `bench-result.json` in the workspace root using this shape.

```json
{"findings": [{"file": "<staged path>", "line_start": 1, "line_end": 1, "blocking": true, "category": "correctness", "summary": "<specific defect and consequence>"}]}
```

Use positive, inclusive line numbers in the staged post-change file. Categories are `correctness`, `concurrency`, `data-loss`, `security`, `error-handling`, `resource-leak`, `api-contract`, `test-gap`, and `docs`.
