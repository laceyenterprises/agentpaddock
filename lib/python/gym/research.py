"""Bounded research briefs and public web snapshot evidence."""

from __future__ import annotations

import hashlib
import json
import re

from gym import grader, outcomes
from gym.fact_judge import FactJudgeRequest, eligible_judges, judge_research

PROFILE = "metered-web"
VERSION = 1
MAX_SOURCES = 2
MAX_SOURCE_BYTES = 32768
MAX_FACTS = 5
MAX_CLAIMS = 8
MAX_CLAIM_CHARS = 400
MAX_JUDGE_CALLS = 2 * 2 * (MAX_FACTS + MAX_CLAIMS)
PUBLIC_URL = re.compile(
    r"https://raw\.githubusercontent\.com/[\w.-]+/[\w.-]+/[0-9a-f]{40}/[\w.-]+(?:/[\w.-]+)*",
    re.ASCII,
)


def _read(task, name, *, private=False):
    root = task.task_dir
    path = root / name
    verifiers = grader._VERIFIER_FILES.get() if private else None
    public_inputs = grader._TASK_INPUTS.get() if not private else None
    if verifiers is not None:
        data = verifiers[path]
        if isinstance(data, Exception):
            raise data
    else:
        if public_inputs is not None:
            entries = public_inputs[root]
            if isinstance(entries, Exception):
                raise ValueError("research task inputs were not pinned") from entries
            _, path = entries[name]
            if path is None:
                raise ValueError("research input must be a file")
        with path.open("rb") as stream:
            data = stream.read(MAX_SOURCE_BYTES + 1)
    if len(data) > MAX_SOURCE_BYTES:
        raise ValueError("research input exceeds its byte cap")
    return data


def snapshots(task):
    """Return hash-verified immutable public snapshots bound to the task."""
    if task.task_dir is None or task.research is None:
        raise ValueError("research task inputs unavailable")
    sources = json.loads(_read(task, task.research["sources"]))
    if not isinstance(sources, list) or not 1 <= len(sources) <= MAX_SOURCES:
        raise ValueError("invalid research source count")
    result = {}
    for entry in sources:
        url, filename, sha = (entry[k] for k in ("url", "file", "sha256"))
        if (
            not PUBLIC_URL.fullmatch(url)
            or any(part in {".", ".."} for part in url.split("/"))
            or url in result
            or not re.fullmatch(r"sources/[a-z0-9-]+\.md", filename)
            or not re.fullmatch(r"[0-9a-f]{64}", sha)
        ):
            raise ValueError("invalid research source provenance")
        content = _read(task, filename)
        if not content.strip() or hashlib.sha256(content).hexdigest() != sha:
            raise ValueError("research snapshot unavailable or changed")
        result[url] = (sha, content.decode("utf-8"))
    return result


def inputs(task):
    sources = snapshots(task)
    rubric = json.loads(_read(task, task.research["rubric"], private=True))
    oracle = json.loads(_read(task, task.research["oracle"], private=True))
    if (
        not isinstance(rubric, dict)
        or not isinstance(oracle, dict)
        or rubric.keys() != oracle.keys()
    ):
        raise ValueError("research rubric and oracle differ")
    if not 1 <= len(rubric) <= MAX_FACTS:
        raise ValueError("invalid research fact count")
    for fact, weight in rubric.items():
        statement, url, quote = (oracle[fact][k] for k in ("text", "url", "quote"))
        if (
            type(weight) is not int
            or not 1 <= weight <= 100
            or not isinstance(statement, str)
            or not 1 <= len(statement.strip()) <= MAX_CLAIM_CHARS
            or not isinstance(quote, str)
            or not quote.strip()
            or url not in sources
            or quote not in sources[url][1]
        ):
            raise ValueError("research oracle has an unpinned fact")
    return sources, rubric, oracle


def grade(task, answer, judges, web):
    """Grade the structured brief. Each statement in the brief is a claim."""
    requests_made = web.get("requests") if web is not None else 0
    evidence = {
        "version": VERSION,
        "profile": PROFILE if web is not None else "snapshot-replay",
        "sourceRequests": requests_made if type(requests_made) is int else None,
        "judgeCalls": 0,
        "publicSources": False,
        "distinctJudgeVendors": 0,
        "judges": [],
    }
    try:
        sources, rubric, oracle = inputs(task)
    except (OSError, ValueError, KeyError, TypeError):
        return outcomes.ERROR, "research_snapshots_or_oracle_unavailable", evidence
    evidence["sources"] = [
        {"url": url, "sha256": sha} for url, (sha, _) in sources.items()
    ]
    if web is not None and (
        web.get("verified") != {url: sha for url, (sha, _) in sources.items()}
        or type(requests_made) is not int
        or requests_made != len(sources)
    ):
        return outcomes.ERROR, "research_live_sources_unavailable", evidence
    evidence["publicSources"] = web is not None
    claims = answer["claims"]
    if len(claims) > MAX_CLAIMS or any(
        not 1 <= len(claim["text"].strip()) <= MAX_CLAIM_CHARS
        or len(claim["text"]) > MAX_CLAIM_CHARS
        or len(claim["citation_url"]) > 500
        for claim in claims
    ):
        return outcomes.FORMAT_FAILED, "research_claim_bounds", evidence
    if not eligible_judges(judges):
        return outcomes.ERROR, "research_cross_vendor_judges_unavailable", evidence
    first = judges[0]
    second = next(
        j
        for j in judges
        if j.vendor.strip().casefold() != first.vendor.strip().casefold()
    )
    requests = [
        FactJudgeRequest(
            "research",
            VERSION,
            f"claim-{index}",
            claim["text"],
            sources[claim["citation_url"]][1],
            research=True,
        )
        if claim["citation_url"] in sources
        else None
        for index, claim in enumerate(claims)
    ]
    for judge in (first, second):
        usage = []
        failure = None

        def check(request):
            nonlocal failure
            label, attempts, failure = judge_research(judge, request)
            evidence["judgeCalls"] += len(attempts)
            usage.extend(attempts)
            return label

        labels = []
        for request in requests:
            labels.append(check(request) if request is not None else False)
            if failure:
                break
        document = "\n".join(
            claim["text"] for claim, label in zip(claims, labels) if label is True
        )
        facts = []
        if not failure:
            for index, fact in enumerate(rubric):
                request = FactJudgeRequest(
                    "research",
                    VERSION,
                    f"fact-{index}",
                    oracle[fact]["text"],
                    document,
                    research=True,
                )
                facts.append(check(request) if document else False)
                if failure:
                    break
        valid = failure is None
        recalled = sum(weight for weight, label in zip(rubric.values(), facts) if label)
        unsupported = labels.count(False)
        passed = (
            valid
            and recalled * 10 >= sum(rubric.values()) * 7
            and bool(labels)
            and unsupported * 4 <= len(labels)
        )
        evidence["judges"].append(
            {
                "vendor": judge.vendor.strip().casefold(),
                "judgeId": judge.judge_id,
                "valid": valid,
                "passed": passed if valid else None,
                "recall": recalled / sum(rubric.values()) if valid else None,
                "unsupportedShare": (unsupported / len(labels) if labels else 1.0)
                if valid
                else None,
                "factLabels": facts,
                "claimLabels": labels,
                "modelUsage": usage,
            }
        )
        if failure:
            return outcomes.ERROR, failure, evidence
        evidence["distinctJudgeVendors"] += 1
    a, b = evidence["judges"]
    evidence["agreement"] = {
        "verdict": a["passed"] == b["passed"],
        "factLabels": a["factLabels"] == b["factLabels"],
        "claimLabels": a["claimLabels"] == b["claimLabels"],
    }
    if not evidence["agreement"]["verdict"]:
        return outcomes.ERROR, "research_grade_indeterminate", evidence
    return (outcomes.PASSED if a["passed"] else outcomes.FAILED), None, evidence
