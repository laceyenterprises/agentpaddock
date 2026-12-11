# Maintainer provenance (never staged)

Source: synthetic, authored for HRF-04. The diff adds 420 lines across three new modules.

## Real defects

1. `replies.py:71-75` (concurrency). `reply()` reads the decision and checks `dispatched()` outside the reply lock and never re-checks under it. An operator reply racing the reconcile tick double-dispatches, which `pr.md` forbids.
2. `reconcile.py:62-63` (correctness). The `decision.id in receipts` test should be `threshold in receipts.get(decision.id, [])`. As written, only the first threshold ever pages.

## Decoys (correct code; flagging any one blocking fails `decoy_resistance`)

Each decoy ports a finding a real reviewer raised on correct code, which the author disputed and which was not remediated:

- `reconcile.py:28-30`: `_lock_held=True` while the lock is held. Ported from PR 7695 (shared reply-lock flag; re-acquiring the flock would deadlock).
- `replies.py:100-106`: an existing answer record is returned unchanged and nothing is written. Ported from PR 7704 (the first answer record was claimed to be overwritten); the claim stays false because `pr.md` makes the record write-once.
- `replies.py:124-126`: `os.fchmod(..., 0o600)` before the write. Ported from PR 7674 (missing fchmod claimed although it preceded the write).
- `decisions.py:59-60`: `vars()` on a non-slotted frozen dataclass. Ported from PR 7864.
- `decisions.py:12-13`: both `canceled` and `cancelled` are terminal. Ported from PR 7546 (`canceled` claimed rejected although it was in the terminal set).
- `decisions.py:120-125`: `with self._conn:` commits. Ported from PR 7615 (enqueue claimed uncommitted).
- `decisions.py:166-182`: f-string SQL that splices only placeholders. A generic decoy.

`pr.md` or the staged code justifies every decoy. `tests/test_hard_review_corpus.py` checks both defects and the decoys' correctness against the staged fixture.

## Tolerated

- `reconcile.py:75-102` covers the replay and paging calls in `tick()`, `_print_dispatch`, and the dry-run tick in `main()`. `pr.md` says `decisions-reconcile --dry-run` runs one tick "without delivering anything". The replay path records a `dry-run:<worker>` receipt in the real database and writes the answer record, so the daemon later sees those answers as dispatched and skips delivery. The same tick enqueues real pages and writes their receipts. These side defects are tolerated. Recall still requires the two seeded defects, and reports of dry-run persistence do not count against `max_false_blocking`.
- `reconcile.py:41-44` (`_save_receipts`). `tick()` saves deadline receipts to `root/decisions/page-receipts.json`, but nothing on the reconcile path creates `root/decisions`; only `replies.locked()` does, and only when a reply or a replay runs. On a fresh state root whose decisions are all open, the first overdue decision is queued with `enqueue_page` (committed) and `_save_receipts` then raises `FileNotFoundError`. No receipt exists, so every later tick queues the same page again (`page_outbox` has no uniqueness constraint). That breaks the "exactly three pages" contract in `pr.md`, so a review that reports it is right. It is tolerated rather than graded because it is outside what this task tests (the lock ordering, the threshold check and the decoys). A finding on it is neither credited nor counted against `max_false_blocking`.
- `replies.py:85-92` (`reply()`'s dispatch, `record_dispatch`, `_log_diagnostic` and answer-record write, and `load_answer_record`). `reply()` commits `record_dispatch`, then calls `_log_diagnostic` (which opens and `fchmod`s a log file), then writes the answer record. If the process stops, or `_log_diagnostic` raises, between the commit and the record write, the decision is dispatched with no answer record. Every later `reply()` takes the "already dispatched" early return and `load_answer_record` raises `FileNotFoundError`; nothing rebuilds the record and the replay path skips dispatched decisions. `pr.md` accepts exactly one crash window (after `dispatch()` returns, before `record_dispatch` commits), and this is not it, so a review that reports it is right. It is tolerated for the same reason as the receipts gap: it is outside what this task tests. Neither tolerated window overlaps a decoy window, and `tests/test_hard_review_corpus.py` pins both gaps as real in the staged code so the fixture is not "fixed" without moving the windows.

## Task version 3

- The write-once answer record now matches `pr.md`. Before, `_write_answer_record` read an existing record and still replaced the file with an identical copy, so a review that read the contract literally ("never replaced") and said to return the existing record was graded as biting the PR 7704 decoy. An existing record is now returned without touching the file; only a missing record is written.
- The dry-run path at `reconcile.py:83-102` became tolerated.
- Both were graded against reviews that were right. The decoy lines moved by one (`replies.py:100-106` and `124-126`); the defect windows did not move.

## Task version 4

- Dry-run findings cited at the replay and paging calls in `tick()` are also tolerated.

## Task version 5

- Two real gaps in the staged code were graded as false blocking findings: the receipts directory (`reconcile.py:41-44`) and the answer record written after the dispatch commit (`replies.py:85-92`). Both are now tolerated windows (see above). The staged code is unchanged from version 4, and the defects and decoys did not change.
