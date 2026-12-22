A software factory wants to document how its packages were built and choose a stronger target for hosted builds. Explain what provenance describes, the minimum required at Build L1, what changes at L2, and what Build L3 adds.

Use the public web snapshot in `reference.md` and its exact source URL in
`sources.json`. Write `bench-result.json` with a `claims` array of up to eight
objects, each with `text` (one complete claim, at most 400 characters) and
`citation_url` (the pinned URL, or an empty string if unsupported). The claims
in order are the entire brief. Keep each claim independently checkable.

```json
{"claims": [{"text": "<one complete claim>", "citation_url": "<pinned URL>"}]}
```
