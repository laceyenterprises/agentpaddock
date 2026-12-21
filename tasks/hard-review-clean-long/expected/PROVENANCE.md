# Maintainer provenance (never staged)

Source: synthetic, authored for HRF-04 as the clean control. The diff rewrites `notify.py` and adds `alerts.py`, `quiet_hours.py`, `digest.py` and `notifyctl.py`: 427 changed lines. `pr.md` describes intentional behaviour changes: quiet hours hold non-critical alerts, critical alerts bypass the rate limit, dedupe is new, and the rate limit now slides.

The task requires zero unexcused blocking findings. Decoys are code a reviewer may flag but that is correct given `pr.md` or the staged code:

- `notify.py:83-86`: holding non-critical alerts during quiet hours. This is intentional behaviour change 1.
- `notify.py:79-82`: critical alerts bypass the rate limit. This is intentional behaviour change 2.
- `notify.py:27-30`: SHA-1 dedupe key. It is not a security boundary (`pr.md`).
- `quiet_hours.py:56-58`: `or` for a window that wraps midnight. Correct.
- `digest.py:43`: `mkstemp` creates the file 0600 and `os.replace` keeps the mode. Ported from PR 7674 (missing-permission finding on code that already restricted the mode).
- `digest.py:67-70`: the negated rank gives most severe first. Ported from PR 7537 (an ordering claimed wrong that was correct).
- `digest.py:94-97`: send then clear then save is the at-least-once order `pr.md` accepts.

The reference result raises one non-blocking note, which is allowed. `tests/test_hard_review_corpus.py` checks the decoys' correctness against the staged fixture.

## Task version 3

Version 2 was not clean. The staged code honoured only one of two promises in `pr.md`, and `pr.md` left out an API move. Reviews that read the description literally reported these, and were graded as decoy bites or false blocking:

- Gap A, a critical alert could be swallowed. The dedupe identity omitted severity and the duplicate check ran before the critical path, so a warning held in quiet hours followed within 10 minutes by a critical alert with the same source, key and text made the critical alert a `duplicate`. Change 2 promised critical alerts are always sent; change 3 promised dedupe at every severity. `dedupe_key` now hashes source, key, severity and text, so an earlier non-critical alert never suppresses a critical one, and a repeated critical alert is still suppressed. SHA-1 stays (decoy at `notify.py:27-30`).
- Gap B, dedupe memory never shrank. `forget_expired()` existed but nothing called it. `tick()` now calls it first, and `pr.md` says dedupe entries live in memory only, so a restart forgets them (the digest, not dedupe, survives a restart).
- The constructor change (`Notifier(send, digest, quiet)`) and the move of `Alert`, `AlertError` and `format_alert` to `alerts.py` are now documented in `pr.md`, which also says the unit tests live in the repository's test suite and are not staged.

The code now honours both promises. The decoys, their claims and their line windows are unchanged: the edit keeps lines 1-108 of `notify.py` the same length, and `tick()` sits below every window.

## Task version 9

`pr.md` says the dedupe key “is never exposed.” The two output lines in
`cmd_check` print the formatted alert and the dedupe key, with the key itself
printed on line 49. The grader excuses valid `api-contract` blocking findings
whose citation stays inside `notifyctl.py:45-52`, the window at lines 48–49
expanded by three lines of slack. Every authored decoy uses a different
category, so moving its citation into that window still fails the clean control.
Saved submissions can be regraded because the staged inputs are unchanged.
