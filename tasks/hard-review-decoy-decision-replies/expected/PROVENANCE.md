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

- `reconcile.py:83-102` (dry-run path: `_print_dispatch` and the dry-run tick in `main()`). `pr.md` says `decisions-reconcile --dry-run` runs one tick "without delivering anything", but the dry-run tick passes `_print_dispatch` into `tick()`. The replay path therefore records a `dry-run:<worker>` dispatch receipt and writes the answer record in the real database, so the daemon later sees those answers as dispatched and never delivers them. That breaks exactly-once dispatch, so a review that reports it is right. It is tolerated rather than graded because it is a side defect of how the fixture was assembled, not one of the seeded defects the task measures; recall still needs only the two real defects. A finding on it neither earns defect credit nor counts against `max_false_blocking`.

## Task version 3

- The write-once answer record now matches `pr.md`. Before, `_write_answer_record` read an existing record and still replaced the file with an identical copy, so a review that read the contract literally ("never replaced") and said to return the existing record was graded as biting the PR 7704 decoy. An existing record is now returned without touching the file; only a missing record is written.
- The dry-run path is tolerated (see above).
- Both were graded against reviews that were right. The decoy lines moved by one (`replies.py:100-106` and `124-126`); the defect windows did not move.
