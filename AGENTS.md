# AGENTS.md

Rules for anyone changing Paddock, human or agent. Each one is enforced by a
check in `ci / fast`, the single required check.

## Records stay in the pull request body

Reviewers, review bots, merge automation and build agents keep their records
in the pull request body or its comments: verdicts, findings, remediation
notes, validation and acceptance write-ups, run logs. None of it is committed.
A record in the tree is permanent, public and soon wrong.

`scripts/internal_note_guard.py` rejects a tree holding such a record. If it
flags your change, move the text into the pull request body. Write a result as
a results document under `results/` (see [CONTRIBUTING.md](CONTRIBUTING.md)),
never as a report.

## The repository is public from its first commit

Every push runs `scripts/publication_scan.py`. It refuses secrets and
credentials, secret-manager references, home-directory paths, tailnet
addresses, private-network URLs, machine hostnames, other repositories of the
publishing organization, the operator's identity, and `github.io` links. The
site is served only at [agentpaddock.ai](https://agentpaddock.ai).

The pre-push mirror runs both scans with `--tracked-only`: they inspect
index blobs (including staged additions) and unpublished commits reachable from HEAD
(excluding commits reachable from any remote-tracking ref),
excluding untracked local metadata. Only HEAD is checked; pushes of other refs
need a separate scan. The index includes staged work even though a push does not
publish it. Tracked-only scans require the repository root and identify findings
by blob ID. Already-published history belongs to separate audit tooling. Editing or deleting a local file, even in
a later commit, cannot hide content in the history being published. Gitlinks
are skipped because their content belongs to a separate repository. Tracked
files in cache or build directories are still checked. Git reads retry known
transient host failures up to three times with bounded backoff; permanent
errors fail immediately. Without that flag, the scans inspect the full tree
outside their built-output and cache exclusions, including exports without Git.

In a checkout containing untracked tool directories, run both scans with
`--tracked-only`, which is what the pre-push check runs. Default mode scans
everything on disk outside the documented exclusions and is what CI runs on a
clean checkout.

A test may need a refused value on purpose, such as a URL with credentials that
the code must reject. Mark that line with
`publication-scan: allow(<category>): <reason>`; the marker covers one
category on one line. Prefer building the value from fragments in the test.

## CI budget

Actions minutes cost money, so CI does only what must gate a merge:

- Two workflows exist, and only two: `ci` (job `fast`) and `pages`.
- `ci / fast` runs on `ubuntu-latest` with one Python and a 5-minute timeout,
  for pull requests and pushes to `main`, with `paths` filters and
  `concurrency` that cancels superseded runs. It runs the publication scan, the
  internal-note guard, the CI-policy test and the fast unit subset.
- `pages` builds the site from `results/` on pushes to `main` or manual
  dispatch, only when the repository variable `PADDOCK_SITE_LIVE` is `true`.
  Until then the job is skipped and nothing is built or deployed. To launch,
  enable Pages for the repository and set that variable to `true`; nothing
  else changes.
- No schedules, matrices, macOS, Windows or larger runners. No eval,
  benchmark, live-model or Docker-containment jobs: run those on your machine
  and submit a run bundle. The runner has Docker, so `ci / fast` sets
  `PADDOCK_NO_DOCKER=1` and the Docker-backed tests skip there.

`tests/test_ci_policy.py` enforces every line above. Any workflow change is
cost change control: the pull request quotes the maintainer's authorization,
and the policy test must still pass.

The fast unit subset is the explicit list in the [ci workflow](.github/workflows/ci.yml).
Add a test file there when it runs standalone in seconds. The fast subset runs
with `pytest -n 4 --dist loadfile`. Keep collection order and parameter IDs
deterministic across workers, and keep writable test state in temporary
directories. Docker-backed tests and the slow corpora run locally
(`python3 -m pytest tests -q`).
