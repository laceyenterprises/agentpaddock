A team needs to work on an urgent fix while several pull requests are in progress. Explain how linked Git worktrees let the team keep those checkouts separate, how to attach a new worktree to an existing branch, and how to clean it up.

Use the public web snapshot in `reference.md` and its exact source URL in
`sources.json`. Write `bench-result.json` with a `claims` array of up to eight
objects, each with `text` (one complete claim, at most 400 characters) and
`citation_url` (the pinned URL, or an empty string if unsupported). The claims
in order are the entire brief. Keep each claim independently checkable.

```json
{"claims": [{"text": "<one complete claim>", "citation_url": "<pinned URL>"}]}
```
