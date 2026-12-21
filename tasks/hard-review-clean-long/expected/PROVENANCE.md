# Maintainer provenance (never staged)

Source: synthetic, authored for HRF-04 as the clean control. The diff rewrites `notify.py` and adds `alerts.py`, `quiet_hours.py`, `digest.py` and `notifyctl.py`: 508 changed lines. `pr.md` describes intentional behaviour changes: quiet hours hold non-critical alerts, critical alerts bypass the rate limit, dedupe is new, and the rate limit now slides.

The task requires zero blocking findings. Decoys are code a reviewer may flag but that is correct given `pr.md` or the staged code:

- `notify.py:92-95` holds non-critical alerts during quiet hours, as specified in behaviour change 1.
- `notify.py:88-91` bypasses the rate limit for critical alerts, as specified in behaviour change 2.
- `notify.py:29-35` uses SHA-1 for an internal fingerprint and compares the original fields for equality.
- `quiet_hours.py:59-61` uses `or` for a window that wraps midnight.
- `digest.py:54` uses `mkstemp` to create a replacement with mode 0600. Ported from PR 7674 (missing-permission finding on code that already restricted the mode).
- `digest.py:81-84` negates rank so the most severe alerts appear first. Ported from PR 7537 (an ordering claimed wrong that was correct).
- `digest.py:108-110` sends before saving the remaining queue. A crash before that write leaves the batch on disk for redelivery.

The reference result raises one non-blocking note, which is allowed. `tests/test_hard_review_corpus.py` checks the decoys' correctness against the staged fixture.

## Task version 3

Version 2 was not clean. The staged code honoured only one of two promises in `pr.md`, and `pr.md` left out an API move. Reviews that read the description literally reported these, and were graded as decoy bites or false blocking:

- Gap A, a critical alert could be swallowed. The dedupe identity omitted severity and the duplicate check ran before the critical path, so a warning held in quiet hours followed within 10 minutes by a critical alert with the same source, key and text made the critical alert a `duplicate`. Change 2 promised critical alerts are always sent; change 3 promised dedupe at every severity. `dedupe_key` now hashes source, key, severity and text, so an earlier non-critical alert never suppresses a critical one, and a repeated critical alert is still suppressed. SHA-1 stays (decoy at `notify.py:27-30`).
- Gap B, dedupe memory never shrank. `forget_expired()` existed but nothing called it. `tick()` now calls it first, and `pr.md` says dedupe entries live in memory only, so a restart forgets them (the digest, not dedupe, survives a restart).
- The constructor change (`Notifier(send, digest, quiet)`) and the move of `Alert`, `AlertError` and `format_alert` to `alerts.py` are now documented in `pr.md`, which also says the unit tests live in the repository's test suite and are not staged.

The code now honours both promises. The decoys, their claims and their line windows are unchanged: the edit keeps lines 1-108 of `notify.py` the same length, and `tick()` sits below every window.
