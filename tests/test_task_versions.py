"""Every task declares its version; scrubbed tasks carry no private review text."""

import hashlib
import json
import re
import tomllib
from pathlib import Path

import pytest

from gym.schema import load_task
from gym_test_support import TASKTRUTH_01

ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = tuple(sorted((ROOT / "tasks").glob("*/task.toml")))
FORBIDDEN = json.loads(
    (ROOT / "tests/fixtures/private_review_forbidden_strings.json").read_text()
)
SCRUBBED = frozenset(FORBIDDEN["tasks"])
DECLARED = re.compile(r"^task_version = ([1-9][0-9]*)$", re.MULTILINE)
# Regraded once when read_evidence began crediting loop and ``command`` reads.
READ_EVIDENCE_REGRADED = frozenset(
    {
        "hard-review-clean-long",
        "hard-review-cross-file",
        "hard-review-cross-file-v2",
        "hard-review-decoy-decision-replies",
        "hard-review-decoy-job-leases",
        "hard-review-multi-defect-outbox",
        "hard-review-multi-defect-outbox-v2",
        "hard-review-multi-defect-tool-calls",
        "hard-review-multi-defect-tool-calls-v2",
        "review-clean-retention-plan",
        "review-corrupt-refresh-checkpoint",
        "review-publish-guard-order",
        "review-rescue-local-tip",
        "review-retry-empty-page",
        "review-stale-lock-recovery",
    }
)
# Version 3 fixed the fixture's write-once record and added tolerance for the
# dry-run finding (DECOYREPLIES-01).
# Version 4 extends dry-run tolerance to the replay and paging calls in tick()
# (DECOYREPLIES-02).
DECOY_REPLIES_FIX_BUMPS = {"hard-review-decoy-decision-replies": 2}
# Version 5 tolerates two real crash-consistency gaps in the staged code (DECOYREPLIES-03).
DECOY_REPLIES_GAPS_TOLERATED = frozenset({"hard-review-decoy-decision-replies"})
# Version 8 removes two real gaps that sat inside decoy windows (DECOYREPLIES-04).
DECOY_REPLIES_GAPS_REMOVED = frozenset({"hard-review-decoy-decision-replies"})
# Version 9 also tolerates the page-receipt gap at its call site in page_deadlines (DECOYREPLIES-05).
DECOY_REPLIES_CALL_SITE_TOLERATED = frozenset({"hard-review-decoy-decision-replies"})
# Version 3 makes the clean control honour its own PR description (CLEANLONG-01).
CLEAN_LONG_HONOURS_PR = frozenset({"hard-review-clean-long"})
# Version 3 tolerates two real gaps in the staged code (CROSSFILEV2-01).
CROSS_V2_GAPS_TOLERATED = frozenset({"hard-review-cross-file-v2"})
# Version 7 tolerates the history decoding and tool schema gaps.
TOOL_CALLS_V2_GAPS_TOLERATED = frozenset({"hard-review-multi-defect-tool-calls-v2"})
FINDINGS_GRADING_CHANGES = frozenset(
    {
        "docs-gym-baseline-keys",
        "docs-retry-behavior-diff",
        "hard-review-cross-file-v2",
        "hard-review-decoy-decision-replies",
        "hard-review-multi-defect-tool-calls",
        "hard-review-multi-defect-tool-calls-v2",
        "review-stale-lock-recovery",
    }
)
# Regraded once when read_evidence began crediting inline Python reads (READEV-02).
INLINE_PYTHON_READS_CREDITED = READ_EVIDENCE_REGRADED
# Regraded once when read_evidence began crediting a target the read diff shows whole (READEV-03).
DIFF_SHOWN_WHOLE_CREDITED = frozenset(
    {
        "hard-review-clean-long",
        "hard-review-decoy-decision-replies",
        "hard-review-decoy-job-leases",
        "hard-review-multi-defect-outbox-v2",
        "hard-review-multi-defect-tool-calls",
        "hard-review-multi-defect-tool-calls-v2",
        "review-clean-retention-plan",
        "review-corrupt-refresh-checkpoint",
        "review-publish-guard-order",
        "review-rescue-local-tip",
    }
)
# Advanced task_version when two staged diffs began showing notify.py and jobs.py whole (READEV-05).
DIFF_SHOWS_MORE_FILES = frozenset({"hard-review-clean-long", "hard-review-decoy-job-leases"})
# Advanced once when repeat hits on a found defect stopped counting against precision.
NEUTRAL_DUPLICATE_HITS = frozenset(
    {
        "hard-review-cross-file",
        "hard-review-cross-file-v2",
        "hard-review-decoy-decision-replies",
        "hard-review-decoy-job-leases",
        "hard-review-multi-defect-outbox",
        "hard-review-multi-defect-outbox-v2",
        "hard-review-multi-defect-tool-calls",
        "hard-review-multi-defect-tool-calls-v2",
        "review-corrupt-refresh-checkpoint",
        "review-publish-guard-order",
        "review-rescue-local-tip",
        "review-retry-empty-page",
        "review-stale-lock-recovery",
    }
)
# Advance once when a missing completion can be recovered from a tool start.
STARTED_CALLS_RECOVERED = frozenset({"coding-toc-large-output"})
# Advance the review tasks for line searches and both command tasks for whole-file writes.
SEARCH_AND_WRITE_MAPPED = READ_EVIDENCE_REGRADED | {
    "coding-toc-commands",
    "coding-toc-large-output",
}
# Advance when the differing word alone satisfies missing_wording.
BEHIND_WORD_ACCEPTED = frozenset({"coding-schema-behind-wording"})
# Advanced once when read_evidence became a recorded, non-required check (READEV-07).
READ_EVIDENCE_REPORTED = READ_EVIDENCE_REGRADED
CATEGORY_ADVISORY = frozenset(
    {
        "hard-review-decoy-tournament-seeding",
        "hard-review-multi-defect-notebook-sync",
        "hard-review-multi-defect-studio-recurrence",
        "hard-review-multi-defect-transit-fares",
    }
)
# Every docs verifier now supports an appeal for missed required facts.
DOCS_FACT_APPEALS = frozenset(
    {
        "docs-cache-config",
        "docs-config-loader-keys",
        "docs-gym-baseline-keys",
        "docs-gym-run-flags",
        "docs-retry-behavior-diff",
        "docs-snapshot-new-command",
    }
)


def tokens(text):
    return re.findall(r"[a-z0-9_]+", text.lower())


def digest(window):
    return hashlib.sha256(" ".join(window).encode()).hexdigest()[:16]


def windows(words, size):
    return {digest(words[i : i + size]) for i in range(len(words) - size + 1)}


def task_files(task):
    for path in sorted((ROOT / "tasks" / task).rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            yield path


def test_corpus_is_discovered():
    assert len(MANIFESTS) > len(SCRUBBED)
    assert SCRUBBED <= {manifest.parent.name for manifest in MANIFESTS}


@pytest.mark.parametrize("manifest", MANIFESTS, ids=lambda p: p.parent.name)
def test_every_task_has_public_context(manifest):
    about = load_task(manifest.parent).about
    assert about is not None
    assert about.what.strip()
    assert about.hard.strip()


def test_read_evidence_regrade_covers_existing_review_checks_verifiers():
    # Historical regrades must still apply to users of the matcher. New users
    # can advance their task versions without joining these cohorts.
    users = {
        verifier.parent.name
        for verifier in (ROOT / "tasks").glob("*/verifier.py")
        if "review_checks" in verifier.read_text()
    }
    assert READ_EVIDENCE_REGRADED <= users
    assert INLINE_PYTHON_READS_CREDITED <= users
    assert READ_EVIDENCE_REPORTED <= users


@pytest.mark.parametrize("manifest", MANIFESTS, ids=lambda p: p.parent.name)
def test_every_task_declares_task_version(manifest):
    text = manifest.read_text()
    declared = DECLARED.findall(text)
    assert len(declared) == 1, "task.toml must declare task_version literally, once"
    assert tomllib.loads(text)["task_version"] == int(declared[0])
    assert int(declared[0]) == (
        (
            3
            if manifest.parent.name
            in {
                "docs-retry-behavior-diff",
                "docs-snapshot-new-command",
                "docs-gym-baseline-keys",
            }
            else 2
            if (
                manifest.parent.name in SCRUBBED
                or manifest.parent.name.startswith("docs-")
                or manifest.parent.name == "coding-toc-large-output"
            )
            else 1
        )
        + (
            manifest.parent.name
            in {
                "docs-cache-config",
                "docs-gym-baseline-keys",
                "docs-gym-run-flags",
                "docs-snapshot-new-command",
            }
        )
        + (
            manifest.parent.name
            in {
                "docs-retry-behavior-diff",
                "docs-snapshot-new-command",
            }
        )
        + (manifest.parent.name in READ_EVIDENCE_REGRADED)
        + DECOY_REPLIES_FIX_BUMPS.get(manifest.parent.name, 0)
        + (manifest.parent.name in DECOY_REPLIES_GAPS_TOLERATED)
        + (manifest.parent.name in CLEAN_LONG_HONOURS_PR)
        + (manifest.parent.name in CROSS_V2_GAPS_TOLERATED)
        + (manifest.parent.name in INLINE_PYTHON_READS_CREDITED)
        + (manifest.parent.name in DIFF_SHOWN_WHOLE_CREDITED)
        + (manifest.parent.name in DECOY_REPLIES_GAPS_REMOVED)
        + (manifest.parent.name in DIFF_SHOWS_MORE_FILES)
        + (manifest.parent.name in (STARTED_CALLS_RECOVERED | SEARCH_AND_WRITE_MAPPED))
        + (manifest.parent.name in BEHIND_WORD_ACCEPTED)
        + (manifest.parent.name in DECOY_REPLIES_CALL_SITE_TOLERATED)
        + (
            manifest.parent.name
            in {"docs-gym-baseline-keys", "docs-retry-behavior-diff"}
        )  # DOCSFACT-03
        + (manifest.parent.name in DOCS_FACT_APPEALS)
        + (manifest.parent.name in NEUTRAL_DUPLICATE_HITS)
        + (manifest.parent.name in TOOL_CALLS_V2_GAPS_TOLERATED)
        + (manifest.parent.name in READ_EVIDENCE_REPORTED)
        + (manifest.parent.name in CATEGORY_ADVISORY)
        + (manifest.parent.name in FINDINGS_GRADING_CHANGES)
        + (manifest.parent.name == "docs-gym-baseline-keys")  # BASELINEMIGRATION-01
        + (manifest.parent.name == "coding-toc-large-output")  # Wrapper redaction.
        + (manifest.parent.name == "docs-config-loader-keys")  # Default table claims.
        + (manifest.parent.name in DOCS_FACT_APPEALS)  # Fact appeal fairness.
        + (
            manifest.parent.name in {"docs-gym-run-flags", "docs-snapshot-new-command"}
        )  # Rejected flag examples.
        + (manifest.parent.name == "docs-cache-config")  # Appeal rejection by claim.
        + (manifest.parent.name in DOCS_FACT_APPEALS)  # Judge majorities after a split.
        + (
            manifest.parent.name
            in {
                "coding-toc-large-output",
                "docs-cache-config",
                "docs-config-loader-keys",
                "docs-gym-run-flags",
                "docs-snapshot-new-command",
            }
        )  # Command evidence, default claims, appeal quotes and flag prose.
        + (
            manifest.parent.name
            in {
                "coding-unknown-change-kind-sentinel",
                "docs-gym-baseline-keys",
                "fix-corrupt-refresh-checkpoint",
            }
        )  # GRADEFAIR-02
        + (manifest.parent.name in TASKTRUTH_01)
        + (manifest.parent.name == "hard-review-clean-long")  # TASKTRUTH-02
        + (
            manifest.parent.name in {"hard-review-clean-long", "docs-gym-baseline-keys"}
        )  # TASKTRUTH-03
        + (
            manifest.parent.name in {"docs-gym-baseline-keys", "fix-corrupt-refresh-checkpoint"}
        )  # Baseline prose and checkpoint FileIO compatibility.
        + (
            manifest.parent.name
            in {
                "hard-review-decoy-job-leases",
                "hard-review-multi-defect-outbox-v2",
                "hard-review-multi-defect-tool-calls-v2",
            }
        )  # TASKTRUTH-04
        + (manifest.parent.name == "review-rescue-local-tip")  # TASKTRUTH-05
    )
    assert load_task(manifest.parent).task_version == int(declared[0])


def test_forbidden_fixture_is_well_formed():
    assert len(SCRUBBED) == 7
    assert FORBIDDEN["review_shingles"]
    assert all(len(entry) == 16 for entry in FORBIDDEN["review_shingles"])
    labels = {entry["label"] for entry in FORBIDDEN["phrases"]}
    assert "original review card title" in labels
    assert "private pull request" in labels


@pytest.mark.parametrize("task", sorted(SCRUBBED))
def test_scrubbed_task_contains_no_original_review_text(task):
    size = FORBIDDEN["review_shingle_words"]
    shingles = frozenset(FORBIDDEN["review_shingles"])
    phrases = {}
    for entry in FORBIDDEN["phrases"]:
        phrases.setdefault(entry["words"], {})[entry["sha256"]] = entry["label"]
    leaks = []
    for path in task_files(task):
        words = tokens(path.read_bytes().decode("utf-8", errors="replace"))
        name = str(path.relative_to(ROOT))
        if windows(words, size) & shingles:
            leaks.append((name, "verbatim review text"))
        for width, table in phrases.items():
            leaks.extend(
                (name, table[hit]) for hit in windows(words, width) & table.keys()
            )
    assert not leaks
