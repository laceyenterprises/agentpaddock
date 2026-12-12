# Maintainer provenance (never staged)

Source: synthetic, authored for HRF-04. The diff adds 434 lines across three new modules.

## Real defects

1. `replies.py:71-75` (concurrency). `reply()` reads the decision and checks `dispatched()` outside the reply lock and never re-checks under it. An operator reply racing the reconcile tick double-dispatches, which `pr.md` forbids.
2. `reconcile.py:70-71` (correctness). The `decision.id in receipts` test should be `threshold in receipts.get(decision.id, [])`. As written, only the first threshold ever pages.

## Decoys (correct code; flagging any one blocking fails `decoy_resistance`)

Each decoy ports a finding a real reviewer raised on correct code, which the author disputed and which was not remediated:

- `reconcile.py:33-35`: `_lock_held=True` while the lock is held. Ported from PR 7695 (shared reply-lock flag; re-acquiring the flock would deadlock). The re-entry is the right call, and the loop around it has no other gap: a replay that raises is logged and skipped, and the next decision still replays.
- `replies.py:100-106`: an existing answer record is returned unchanged and nothing is written. Ported from PR 7704 (the first answer record was claimed to be overwritten); the claim stays false because `pr.md` makes the record write-once.
- `replies.py:124-126`: `os.fchmod(..., 0o600)` before the write. Ported from PR 7674 (missing fchmod claimed although it preceded the write).
- `decisions.py:59-60`: `vars()` on a non-slotted frozen dataclass. Ported from PR 7864.
- `decisions.py:12-13`: both `canceled` and `cancelled` are terminal. Ported from PR 7546 (`canceled` claimed rejected although it was in the terminal set).
- `decisions.py:120-125`: `with self._conn:` commits. Ported from PR 7615 (enqueue claimed uncommitted).
- `decisions.py:166-189`: f-string SQL that splices only placeholders. A generic decoy. Every value is bound, and the surrounding code has no other gap: pruning keeps an answered decision whose answer was never dispatched, and deletes the dispatch and page rows only of the decisions it deletes.

`pr.md` or the staged code justifies every decoy. `tests/test_hard_review_corpus.py` checks both defects and the decoys' correctness against the staged fixture.

## Tolerated

- `reconcile.py:83-110` covers the replay and paging calls in `tick()`, `_print_dispatch`, and the dry-run tick in `main()`. `pr.md` says `decisions-reconcile --dry-run` runs one tick "without delivering anything". The replay path records a `dry-run:<worker>` receipt in the real database and writes the answer record, so the daemon later sees those answers as dispatched and skips delivery. The same tick enqueues real pages and writes their receipts. These side defects are tolerated. Reports of dry-run persistence do not count against `max_false_blocking`.
- `reconcile.py:49-52` (`_save_receipts`). `tick()` saves deadline receipts to `root/decisions/page-receipts.json`, but nothing on the reconcile path creates `root/decisions`; only `replies.locked()` does, and only when a reply or a replay runs. On a fresh state root whose decisions are all open, the first overdue decision is queued with `enqueue_page` (committed) and `_save_receipts` then raises `FileNotFoundError`. No receipt exists, so every later tick queues the same page again (`page_outbox` has no uniqueness constraint). That breaks the "exactly three pages" contract in `pr.md`, so a review that reports it is right. It is tolerated rather than graded because it is outside what this task tests (the lock ordering, the threshold check and the decoys). A finding at the helper is exempt from `max_false_blocking` and lies outside defect slack.
  The same gap is tolerated at both places reviews cite it: the receipt helper `_save_receipts` (`reconcile.py:49-52`) and its call site in `page_deadlines` (`reconcile.py:73-75`, from `store.enqueue_page(...)` through `_save_receipts(...)`), because the commit-then-receipt sequence is the gap and reviews cite either end. The call-site window sits outside every decoy. With three lines of slack, it exempts any uncredited, non-decoy blocking citation that reaches `70-78`, including duplicates on the threshold defect at `70-71`. A finding about the benign answer race cited only at the `open_decisions()` scan still consumes the false-blocking allowance. A citation for the same race that stretches into `70-78` can avoid that charge.
- `replies.py:85-92` (`reply()`'s dispatch, `record_dispatch`, `_log_diagnostic` and answer-record write, and `load_answer_record`). `reply()` commits `record_dispatch`, then calls `_log_diagnostic` (which opens and `fchmod`s a log file), then writes the answer record. If the process stops, or `_log_diagnostic` raises, between the commit and the record write, the decision is dispatched with no answer record. Every later `reply()` takes the "already dispatched" early return and `load_answer_record` raises `FileNotFoundError`; nothing rebuilds the record and the replay path skips dispatched decisions. `pr.md` accepts exactly one crash window (after `dispatch()` returns, before `record_dispatch` commits), and this is not it, so a review that reports it is right. It is tolerated for the same reason as the receipts gap: it is outside what this task tests. With slack, an uncredited citation ending at line 95 can be tolerated. A citation extending to line 97 reaches the adjacent decoy's slack and is charged as a decoy hit. `tests/test_hard_review_corpus.py` checks the relevant source lines and reproduces both gaps.

## Task version 3

- The write-once answer record now matches `pr.md`. Before, `_write_answer_record` read an existing record and still replaced the file with an identical copy, so a review that read the contract literally ("never replaced") and said to return the existing record was graded as biting the PR 7704 decoy. An existing record is now returned without touching the file; only a missing record is written.
- The dry-run path (then `reconcile.py:83-102`) became tolerated.
- Both were graded against reviews that were right. The decoy lines moved by one (`replies.py:100-106` and `124-126`); the defect windows did not move.

## Task version 4

- Dry-run findings cited at the replay and paging calls in `tick()` are also tolerated.

## Task version 5

- Two real gaps in the staged code were graded as false blocking findings: the receipts directory (then `reconcile.py:41-44`) and the answer record written after the dispatch commit (`replies.py:85-92`). Both are now tolerated windows (see above). The staged code is unchanged from version 4, and the defects and decoys did not change.

## Task version 8

- Two real gaps inside decoy windows were charged as decoy hits, so a review that reported one correctly failed `decoy_resistance`:
  - `prune_terminal` deleted an answered decision whose answer was never dispatched once it was older than the cutoff, so a dispatcher that stayed down past the cutoff lost the answer (the replay contract in `pr.md`). It sat inside the f-string SQL decoy.
  - One replay that raised aborted `reconcile_answered`, and `answered_undispatched()` returns the same oldest decision first, so no later answer replayed while one worker kept failing. It sat next to the `_lock_held=True` decoy.
- The staged code now handles both: pruning keeps answered decisions with no dispatch row, and a failing replay is logged, left out of the returned list, and skipped. `pr.md` states both. The decoys are unchanged in behaviour, so their claims stay false.
- `reconcile.py` shifted by eight lines. The `reconcile.py` windows moved with it (the threshold defect `70-71`, the dry-run window `83-110`, the receipts window `49-52` and the `_lock_held=True` decoy `33-35`); the `decisions.py` decoy now ends at the function's last line. The two seeded defects and the three tolerated gaps behave as before, and the `decisions.py` decoys before `prune_terminal` did not move.

## Task version 9

- The page-receipt call site at `reconcile.py:73-75` now has a tolerated window. A single finding there can also earn recall credit for the threshold defect through slack when the `70-71` finding is absent. Category checking is advisory, so the call site's `data-loss` category can fail that check while recall passes. With both findings present in either order, recall and the category check pass.
