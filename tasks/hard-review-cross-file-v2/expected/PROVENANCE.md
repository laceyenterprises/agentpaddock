# Maintainer provenance (never staged)

Source: synthetic, authored for HRX-02 as the reworked `hard-review-cross-file`. `Registry._emit` (`registry.py:58-65`) now publishes a dict snapshot instead of the `Entry` object. The diff updates the one consumer it knows about, `webhooks.deliver_change`. The unchanged `audit.record_change` (`audit.py:12-20`) still reads attributes, so it raises `AttributeError` on every event, and `EventBus.publish` (`events.py`) logs and swallows that.

The consumer is reached only through an indirection. `wiring.py` names subscribers as `module:function` strings and resolves them with `importlib`. No file imports `audit`, `record_change` does not appear in `change.diff`, and searching for the changed names (`_emit`, `publish`, `snapshot`, `Entry`) never reaches `audit.py`. The defect is credited any-of the contract change or the consumer; `read_files` covers all five staged modules, including the indirection file.

## Tolerated

Two genuine gaps in the added code are tolerated rather than graded. Both are real against `pr.md`, but both lie outside what this task tests, the cross-file indirection to `audit.record_change`, so a review that reports one is not penalised as a false blocking finding.

- `webhooks.flush` (`webhooks.py:49-62`) catches only `OSError`. `post_json` can also raise `http.client.HTTPException` subclasses (`IncompleteRead` from `response.read()` on a truncated response, `BadStatusLine`). One escapes after the in-flight body was popped and before `PENDING.extendleft(reversed(kept))` runs, so that body and every body already moved to `kept` are lost. `pr.md` says an endpoint that fails keeps its queued bodies for the next flush.
- `Registry._changed` (`registry.py:106-112`) decides "changed nothing" with `entry.snapshot() == before` after the live entry was already mutated. Python equality treats `1` and `True` as equal, so an update from `1` to `true` changes the entry but neither rewrites the file nor publishes an event, leaving disk and memory different. If `_save()` raises, the live entry is already mutated, so retrying the same update compares equal and silently does nothing. `pr.md` says only an operation that "changes nothing" skips the write and the event.

Neither window overlaps either alternative of the seeded defect, and recall is unchanged. `tests/test_hard_review_corpus.py` pins both gaps as real, so fixing the fixture later means moving the windows.

## Task version 3

The staged code is unchanged. Only the two tolerated windows, this note and the version differ from version 2.
