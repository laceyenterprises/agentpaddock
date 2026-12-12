"""Paddock leaderboard results: schema, validation, pricing and aggregation (PDK-04).

``results/`` is the leaderboard's only input. It holds:

* ``results/<date>-<id>.json``: one results document per submitted run bundle or
  import. Each record in it is one cell: one graded attempt of one task by one
  harness configuration and model.
* ``results/prices/<date>.json``: the committed, dated price tables. A record's
  cost is computed from its tokens at the table its document names, and every
  price carries a ``source``: ``provider-invoice-reconciled``, ``published-rate``
  or ``unknown``.
* ``results/meta/changelog.json``: the grading changelog. Each entry states its
  comparability boundary; an entry that voids earlier rows names the
  ``excludedBecause`` tag those rows carry.
* ``results/meta/fairness.json``: the harness-configuration fairness checklist
  and the per-harness audit status.

Nothing here is zero-filled: an unmeasured token count is null, and a cost
without a price source is ``unknown``, never a number.

    python3 scripts/leaderboard.py validate [--results DIR]
    python3 scripts/leaderboard.py from-run RUN.json --id ID --date DATE ...

Stdlib only, so it runs with nothing installed.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import math
import re
import sys
import tempfile
import tomllib
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import urlsplit

MODULE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RESULTS = MODULE_ROOT / "results"

SCHEMA = "paddock-results/v1"
PRICE_SCHEMA = "paddock-price-table/v1"
CHANGELOG_SCHEMA = "paddock-changelog/v1"
FAIRNESS_SCHEMA = "paddock-fairness/v1"

UNKNOWN = "unknown"
RECONCILED = "provider-invoice-reconciled"
PUBLISHED = "published-rate"
PRICED_SOURCES = (RECONCILED, PUBLISHED)
PRICE_SOURCES = (*PRICED_SOURCES, UNKNOWN)

#: Verdicts a verifier graded. Only ``passed`` is a pass; the rest count in n.
GRADED_VERDICTS = frozenset({"passed", "failed", "format_failed", "no_submission"})
#: Infrastructure failures and quarantines: never scored, always excluded.
INFRA_VERDICTS = frozenset(
    {"agent_error", "error", "integrity_hold", "skipped_no_taint_gate", "xfail_shadow"}
)
VERDICTS = GRADED_VERDICTS | INFRA_VERDICTS
PASSED = "passed"

SOURCE_KINDS = ("import", "run")
CHANGE_KINDS = ("grading", "harness", "task", "infrastructure", "pricing")
AUDIT_STATUSES = ("pending", "audited", "passed", "failed")
CHECK_STATUSES = ("pass", "fail", "not-verifiable")

RESULT_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})-([a-z0-9][a-z0-9.-]*)\.json(?:\.gz)?$")
PRICE_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})\.json$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CONFIG_HASH = re.compile(r"^sha256:[0-9a-f]{64}$")
COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
PROVIDER_ID = re.compile(r"^[a-z0-9][a-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._:-]*$")
INFRA_TAG = re.compile(r"^infra:[a-z0-9_]+$")

DOCUMENT_KEYS = {
    "schema",
    "id",
    "date",
    "source",
    "price_table",
    "harness_configs",
    "records",
}
SOURCE_KEYS = {"kind", "description", "evidence"}
RECORD_OPTIONAL_KEYS = {"checks", "entry", "track", "windowLimited"}
RECORD_KEYS = {
    "run_id",
    "suite",
    "task",
    "task_version",
    "attempt",
    "harness",
    "model",
    "verdict",
    "score",
    "tokens",
    "wall_seconds",
    "paddock_commit",
    "excludedBecause",
    "cost",
}
HARNESS_KEYS = {"name", "version", "config_hash"}
MODEL_KEYS = {"provider_id", "reasoning"}
TOKEN_KEYS = ("input", "cache", "output")
COST_KEYS = {"usd", "source", "reason"}
PRICE_KEYS = {"schema", "date", "currency", "unit", "note", "models"}
PRICE_ENTRY_KEYS = {"input", "cache", "output", "source", "as_of", "reference", "note"}
CHANGE_KEYS = {"id", "date", "kind", "summary", "boundary", "excludes"}
FAIRNESS_KEYS = {"schema", "checklist", "audits"}
AUDIT_KEYS = {"harness", "status", "date", "notes"}

Z_95 = 1.959964


class ResultsError(ValueError):
    """``results/`` does not validate; the message lists every problem."""


# ---------------------------------------------------------------- helpers


MAX_DECOMPRESSED_BYTES = 64 * 1024 * 1024


class CompressionError(ValueError):
    """Compressed content cannot be safely read."""


def decompress_content(content: bytes, *, gzip_required: bool = False) -> bytes:
    """Inflate gzip by magic bytes or required suffix, with a 64 MiB output cap."""
    if not gzip_required and not content.startswith(b"\x1f\x8b"):
        return content
    if not content.startswith(b"\x1f\x8b"):
        raise CompressionError("invalid gzip header")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(content), mode="rb") as stream:
            decoded = stream.read(MAX_DECOMPRESSED_BYTES + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise CompressionError("cannot decompress gzip content") from exc
    if len(decoded) > MAX_DECOMPRESSED_BYTES:
        raise CompressionError("gzip content exceeds the 64 MiB decompressed size cap")
    return decoded


def read_document_text(path: Path) -> str:
    content = path.read_bytes()
    if path.name.endswith(".gz"):
        content = decompress_content(content, gzip_required=True)
    elif content.startswith(b"\x1f\x8b"):
        raise CompressionError("gzip results documents require a .json.gz extension")
    return content.decode("utf-8")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def config_hash(descriptor: Mapping[str, Any]) -> str:
    """The ``sha256:`` hash of a harness configuration descriptor's canonical JSON."""
    return (
        "sha256:"
        + hashlib.sha256(canonical_json(descriptor).encode("utf-8")).hexdigest()
    )


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _keys(where: str, value: Any, allowed: set[str], errors: list[str]) -> bool:
    if not isinstance(value, dict):
        errors.append(f"{where}: must be an object")
        return False
    missing = sorted(allowed - value.keys())
    extra = sorted(value.keys() - allowed)
    if missing:
        errors.append(f"{where}: missing {', '.join(missing)}")
    if extra:
        errors.append(f"{where}: unknown {', '.join(extra)}")
    return not missing and not extra


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def wilson(passed: int, n: int, z: float = Z_95) -> tuple[float, float]:
    """The Wilson score interval for ``passed`` of ``n``, as fractions."""
    if n <= 0:
        return 0.0, 0.0
    p = passed / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


# ---------------------------------------------------------------- price tables


@dataclass(frozen=True)
class PriceTable:
    date: str
    models: dict[str, dict[str, Any]]
    note: str


def validate_price_table(name: str, raw: Any) -> list[str]:
    errors: list[str] = []
    where = f"prices/{name}"
    if not _keys(where, raw, PRICE_KEYS, errors):
        return errors
    match = PRICE_NAME.match(name)
    if raw["schema"] != PRICE_SCHEMA:
        errors.append(f"{where}: schema must be {PRICE_SCHEMA}")
    if not match or raw["date"] != match.group(1):
        errors.append(
            f"{where}: file name must be <date>.json matching date {raw['date']!r}"
        )
    if raw["currency"] != "USD" or raw["unit"] != "usd_per_million_tokens":
        errors.append(f"{where}: prices are USD per million tokens")
    if not isinstance(raw["models"], dict):
        errors.append(f"{where}: models must be an object")
        return errors
    for model, entry in sorted(raw["models"].items()):
        at = f"{where}: {model}"
        if not PROVIDER_ID.match(model):
            errors.append(f"{at}: model must be a provider id such as provider/model")
        if not _keys(at, entry, PRICE_ENTRY_KEYS, errors):
            continue
        if entry["source"] not in PRICE_SOURCES:
            errors.append(f"{at}: source must be one of {', '.join(PRICE_SOURCES)}")
        rates = [entry[key] for key in TOKEN_KEYS]
        if entry["source"] == UNKNOWN:
            if any(rate is not None for rate in rates):
                errors.append(f"{at}: an unknown source carries no rate")
        elif not all(_is_number(rate) and rate >= 0 for rate in rates):
            errors.append(
                f"{at}: a {entry['source']} price needs input, cache and output rates"
            )
        if not (isinstance(entry["as_of"], str) and DATE.match(entry["as_of"])):
            errors.append(f"{at}: as_of must be an ISO date")
        elif entry["as_of"] > raw["date"]:
            errors.append(f"{at}: as_of is after the table's date")
        if not _text(entry["reference"]):
            errors.append(f"{at}: every price names its reference")
    return errors


def price_cost(
    tokens: Mapping[str, Any], provider_id: str, table: PriceTable | None
) -> dict[str, Any]:
    """A record's cost at ``table``'s rates; ``unknown`` whenever any input is missing."""

    def unknown(reason: str) -> dict[str, Any]:
        return {"usd": None, "source": UNKNOWN, "reason": reason}

    if table is None:
        return unknown("price_table_missing")
    counts = [tokens.get(key) for key in TOKEN_KEYS]
    if not all(_is_count(count) for count in counts):
        return unknown("tokens_not_measured")
    entry = table.models.get(provider_id)
    if entry is None:
        return unknown("model_not_in_price_table")
    if entry["source"] not in PRICED_SOURCES:
        return unknown("price_source_unknown")
    usd = sum(count * entry[key] for count, key in zip(counts, TOKEN_KEYS)) / 1_000_000
    return {"usd": round(usd, 6), "source": entry["source"], "reason": None}


def format_cost(cost: Mapping[str, Any] | None) -> str:
    """A cost for display: a dollar figure only when it carries a priced source."""
    if not isinstance(cost, Mapping):
        return UNKNOWN
    usd = cost.get("usd")
    if cost.get("source") not in PRICED_SOURCES or not _is_number(usd):
        return UNKNOWN
    return f"${float(usd):,.2f}" if usd >= 0.01 else f"${float(usd):.4f}"


# ---------------------------------------------------------------- changelog / fairness


def validate_changelog(raw: Any) -> list[str]:
    errors: list[str] = []
    where = "meta/changelog.json"
    if not _keys(where, raw, {"schema", "entries"}, errors):
        return errors
    if raw["schema"] != CHANGELOG_SCHEMA:
        errors.append(f"{where}: schema must be {CHANGELOG_SCHEMA}")
    if not isinstance(raw["entries"], list) or not raw["entries"]:
        errors.append(f"{where}: entries must be a non-empty list")
        return errors
    seen: set[str] = set()
    for index, entry in enumerate(raw["entries"]):
        at = f"{where}: entries[{index}]"
        if not _keys(at, entry, CHANGE_KEYS, errors):
            continue
        if not _text(entry["id"]) or entry["id"] in seen:
            errors.append(f"{at}: id must be a unique non-empty string")
        if _text(entry["id"]):
            seen.add(entry["id"])
        if not (isinstance(entry["date"], str) and DATE.match(entry["date"])):
            errors.append(f"{at}: date must be an ISO date")
        if entry["kind"] not in CHANGE_KINDS:
            errors.append(f"{at}: kind must be one of {', '.join(CHANGE_KINDS)}")
        for key in ("summary", "boundary"):
            if not _text(entry[key]):
                errors.append(f"{at}: {key} is required")
        excludes = entry["excludes"]
        if excludes is not None and excludes != f"pre-{entry['id']}":
            errors.append(f"{at}: excludes must be null or 'pre-{entry['id']}'")
    return errors


def fairness_repository_reference(source: str) -> tuple[str, str] | None:
    """Parse a normalized repository path and positive line, with optional context."""
    match = re.fullmatch(
        r"((?:results|lib|batteries|locks|scripts)/[\w./-]+):([1-9]\d*)(?: [^\r\n]+)?",
        source,
    )
    if match and all(part not in {"", ".", ".."} for part in match[1].split("/")):
        return match[1], match[2]
    return None


def valid_fairness_source(source: str) -> bool:
    """Accept HTTPS docs, repository lines, and known telemetry selector roots."""
    if source.startswith("https://"):
        try:
            url = urlsplit(source)
            return bool(url.hostname) and not any(c.isspace() for c in source)
        except ValueError:
            return False
    return fairness_repository_reference(source) is not None or bool(
        re.fullmatch(
            r"(?:run\.[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*"
            r"|(?:records|harness_configs)\[[^\r\n]+\](?:\.[A-Za-z_]\w*)*)",
            source,
        )
    )


def validate_fairness(raw: Any) -> list[str]:
    errors: list[str] = []
    where = "meta/fairness.json"
    if not _keys(where, raw, FAIRNESS_KEYS, errors):
        return errors
    if raw["schema"] != FAIRNESS_SCHEMA:
        errors.append(f"{where}: schema must be {FAIRNESS_SCHEMA}")
    checklist = raw["checklist"]
    check_ids: set[str] = set()
    if not isinstance(checklist, list) or not checklist:
        errors.append(f"{where}: checklist must be a non-empty list")
    else:
        for index, item in enumerate(checklist):
            if _keys(f"{where}: checklist[{index}]", item, {"id", "check"}, errors):
                if not (_text(item["id"]) and _text(item["check"])):
                    errors.append(
                        f"{where}: checklist[{index}] needs an id and a check"
                    )
                elif item["id"] in check_ids:
                    errors.append(f"{where}: checklist ids must be unique")
                else:
                    check_ids.add(item["id"])
    audits = raw["audits"]
    if not isinstance(audits, list):
        errors.append(f"{where}: audits must be a list")
        return errors
    harnesses = set()
    for index, audit in enumerate(audits):
        at = f"{where}: audits[{index}]"
        # Legacy pending entries may omit the additive evidence and sign-off fields.
        optional = (
            {"evidence", "sign_off"} & audit.keys()
            if isinstance(audit, dict)
            else set()
        )
        if not _keys(at, audit, AUDIT_KEYS | optional, errors):
            continue
        if not _text(audit["harness"]):
            errors.append(f"{at}: harness must be a non-empty string")
        else:
            if audit["harness"] in harnesses:
                errors.append(f"{at}: one audit per harness")
            harnesses.add(audit["harness"])
        if audit["status"] not in AUDIT_STATUSES:
            errors.append(f"{at}: status must be one of {', '.join(AUDIT_STATUSES)}")
        if audit["status"] != "pending" and not (
            isinstance(audit["date"], str) and DATE.match(audit["date"])
        ):
            errors.append(f"{at}: a completed audit is dated")
        elif audit["date"] is not None and not (
            isinstance(audit["date"], str) and DATE.match(audit["date"])
        ):
            errors.append(f"{at}: date must be an ISO date or null")
        if not _text(audit["notes"]):
            errors.append(f"{at}: notes must explain the audit status")
        sign_off = audit.get("sign_off")
        if sign_off is not None and not _text(sign_off):
            errors.append(f"{at}: sign_off must be non-empty text or null")
        if sign_off is not None and audit["status"] != "passed":
            errors.append(f"{at}: only a passed audit carries maintainer sign-off")
        evidence = audit.get("evidence")
        legacy = not ({"evidence", "sign_off"} & audit.keys())
        if "evidence" not in audit and audit["status"] == "pending" and legacy:
            continue
        if not isinstance(evidence, list) or not evidence:
            errors.append(f"{at}: evidence must cover every checklist item")
            continue
        seen_checks: set[str] = set()
        all_pass = True
        for number, item in enumerate(evidence):
            check_at = f"{at}: evidence[{number}]"
            if not _keys(check_at, item, {"id", "status", "notes", "sources"}, errors):
                all_pass = False
                continue
            check_id = item["id"]
            if not _text(check_id) or check_id not in check_ids:
                errors.append(f"{check_at}: id must name a checklist item")
            elif check_id in seen_checks:
                errors.append(f"{check_at}: duplicate checklist evidence")
            else:
                seen_checks.add(check_id)
            if item["status"] not in CHECK_STATUSES:
                errors.append(
                    f"{check_at}: status must be one of {', '.join(CHECK_STATUSES)}"
                )
            all_pass = all_pass and item["status"] == "pass"
            if not _text(item["notes"]):
                errors.append(f"{check_at}: notes must explain the finding")
            sources = item["sources"]
            if (
                not isinstance(sources, list)
                or not sources
                or not all(_text(s) for s in sources)
            ):
                errors.append(f"{check_at}: sources must contain evidence references")
            elif not all(valid_fairness_source(s) for s in sources):
                errors.append(
                    f"{check_at}: sources must use HTTPS URLs, repository path:line "
                    "references, or known telemetry selectors"
                )
        if seen_checks != check_ids:
            errors.append(f"{at}: evidence must cover every checklist item")
        if audit["status"] in {"audited", "passed"} and not all_pass:
            errors.append(f"{at}: completed audit requires every check to pass")
        if audit["status"] == "passed" and not _text(sign_off):
            errors.append(f"{at}: passed evidence requires maintainer sign_off")
    return errors


# ---------------------------------------------------------------- results documents


def validate_document(
    name: str,
    raw: Any,
    *,
    price_tables: Mapping[str, PriceTable],
    exclusion_tags: Iterable[str],
) -> list[str]:
    """Every schema problem in one results document; empty when it is valid."""
    errors: list[str] = []
    if not _keys(
        name,
        raw,
        DOCUMENT_KEYS | ({"answers_bundle"} & raw.keys())
        if isinstance(raw, dict)
        else DOCUMENT_KEYS,
        errors,
    ):
        return errors
    if "answers_bundle" in raw:
        bundle = raw["answers_bundle"]
        at = f"{name}: answers_bundle"
        if _keys(at, bundle, {"sha256", "key_id"}, errors):
            if not isinstance(bundle["sha256"], str) or not re.fullmatch(
                r"[0-9a-fA-F]{64}", bundle["sha256"]
            ):
                errors.append(f"{at}: sha256 must be 64 hex characters")
            if not _text(bundle["key_id"]):
                errors.append(f"{at}: key_id must be a non-empty string")
    match = RESULT_NAME.match(name)
    if raw["schema"] != SCHEMA:
        errors.append(f"{name}: schema must be {SCHEMA}")
    if not match or (raw["date"], raw["id"]) != match.groups():
        errors.append(
            f"{name}: file name must be <date>-<id>.json or <date>-<id>.json.gz from its date and id"
        )
    source = raw["source"]
    if _keys(
        f"{name}: source",
        source,
        SOURCE_KEYS | ({"fork"} & source.keys())
        if isinstance(source, dict)
        else SOURCE_KEYS,
        errors,
    ):
        if "fork" in source:
            _validate_pin(f"{name}: source.fork", source["fork"], errors)
        if source["kind"] not in SOURCE_KINDS:
            errors.append(
                f"{name}: source.kind must be one of {', '.join(SOURCE_KINDS)}"
            )
        if not (_text(source["description"]) and _text(source["evidence"])):
            errors.append(f"{name}: source needs a description and its evidence")
    table = (
        price_tables.get(raw["price_table"])
        if isinstance(raw["price_table"], str)
        else None
    )
    if table is None:
        errors.append(
            f"{name}: price_table {raw['price_table']!r} is not in results/prices/"
        )
    configs = raw["harness_configs"]
    if not isinstance(configs, dict):
        errors.append(f"{name}: harness_configs must be an object")
        configs = {}
    for key, descriptor in sorted(configs.items()):
        if not isinstance(descriptor, dict) or config_hash(descriptor) != key:
            errors.append(f"{name}: harness_configs[{key}] does not hash to its key")
    records = raw["records"]
    if not isinstance(records, list) or not records:
        errors.append(f"{name}: records must be a non-empty list")
        return errors
    tags = set(exclusion_tags)
    used: set[str] = set()
    import_kind = isinstance(source, dict) and source.get("kind") == "import"
    for index, record in enumerate(records):
        at = f"{name}: records[{index}]"
        _validate_record(at, record, configs, table, tags, import_kind, errors)
        if isinstance(record, dict) and isinstance(record.get("harness"), dict):
            key = record["harness"].get("config_hash")
            if isinstance(key, str):
                used.add(key)
    for key in sorted(set(configs) - used):
        errors.append(f"{name}: harness_configs[{key}] is not used by any record")
    return errors


def _validate_record(
    at: str,
    record: Any,
    configs: Mapping[str, Any],
    table: PriceTable | None,
    tags: set[str],
    import_kind: bool,
    errors: list[str],
) -> None:
    if not _keys(
        at,
        record,
        RECORD_KEYS | (RECORD_OPTIONAL_KEYS & record.keys())
        if isinstance(record, dict)
        else RECORD_KEYS,
        errors,
    ):
        return
    if "checks" in record:
        _validate_checks(at, record["checks"], errors)
    if not isinstance(record.get("windowLimited", False), bool):
        errors.append(f"{at}: windowLimited must be a boolean")
    if "entry" in record and not valid_id(record["entry"]):
        errors.append(f"{at}: entry must be an entry id")
    if "track" in record:
        _validate_pin(f"{at}: track", record["track"], errors, track=True)
        if (
            isinstance(record["track"], dict)
            and record["track"].get("task_version") != record["task_version"]
        ):
            errors.append(f"{at}: track.task_version disagrees with record")
    for key in ("run_id", "suite", "task"):
        if not _text(record[key]):
            errors.append(f"{at}: {key} is required")
    version = record["task_version"]
    if not (_is_count(version) and version >= 1):
        errors.append(f"{at}: task_version must be a positive integer")
    if record["attempt"] is not None and not (
        _is_count(record["attempt"]) and record["attempt"]
    ):
        errors.append(f"{at}: attempt must be a positive integer or null")
    harness = record["harness"]
    if _keys(f"{at}: harness", harness, HARNESS_KEYS, errors):
        if not _text(harness["name"]):
            errors.append(f"{at}: harness.name is required")
        if harness["version"] is not None and not _text(harness["version"]):
            errors.append(f"{at}: harness.version must be a string or null")
        if not (
            isinstance(harness["config_hash"], str)
            and CONFIG_HASH.match(harness["config_hash"])
        ):
            errors.append(f"{at}: harness.config_hash must be sha256:<64 hex>")
        elif harness["config_hash"] not in configs:
            errors.append(
                f"{at}: harness.config_hash has no descriptor in harness_configs"
            )
    model = record["model"]
    provider_id = None
    if _keys(f"{at}: model", model, MODEL_KEYS, errors):
        provider_id = model["provider_id"]
        if not (isinstance(provider_id, str) and PROVIDER_ID.match(provider_id)):
            errors.append(f"{at}: model.provider_id must look like provider/model")
        if model["reasoning"] is not None and not _text(model["reasoning"]):
            errors.append(f"{at}: model.reasoning must be a string or null")
    verdict = record["verdict"]
    valid_verdict = isinstance(verdict, str) and verdict in VERDICTS
    if not valid_verdict:
        errors.append(f"{at}: verdict {verdict!r} is not a gym outcome")
    score = record["score"]
    if score is not None and not (_is_number(score) and 0 <= score <= 1):
        errors.append(f"{at}: score must be in [0, 1] or null")
    tokens = record["tokens"]
    if _keys(f"{at}: tokens", tokens, set(TOKEN_KEYS), errors):
        if any(
            tokens[key] is not None and not _is_count(tokens[key]) for key in TOKEN_KEYS
        ):
            errors.append(
                f"{at}: token counts are non-negative integers or null, never guessed"
            )
    wall = record["wall_seconds"]
    if wall is not None and not (_is_number(wall) and wall >= 0):
        errors.append(f"{at}: wall_seconds must be a non-negative number or null")
    commit = record["paddock_commit"]
    if commit is None:
        if not import_kind:
            errors.append(f"{at}: a run record names the paddock commit it ran at")
    elif not (isinstance(commit, str) and COMMIT.match(commit)):
        errors.append(f"{at}: paddock_commit must be a hex commit id")
    excluded = record["excludedBecause"]
    if (
        valid_verdict
        and verdict in INFRA_VERDICTS
        and not (isinstance(excluded, str) and INFRA_TAG.match(excluded))
    ):
        errors.append(
            f"{at}: an infrastructure row carries excludedBecause 'infra:<reason>'"
        )
    elif excluded is not None and not (
        isinstance(excluded, str) and (INFRA_TAG.match(excluded) or excluded in tags)
    ):
        errors.append(
            f"{at}: excludedBecause {excluded!r} is neither infra:<reason> "
            "nor a changelog entry's tag"
        )
    cost = record["cost"]
    if (
        _keys(f"{at}: cost", cost, COST_KEYS, errors)
        and isinstance(tokens, dict)
        and isinstance(provider_id, str)
    ):
        if cost["source"] not in PRICE_SOURCES:
            errors.append(
                f"{at}: cost.source must be one of {', '.join(PRICE_SOURCES)}"
            )
        elif cost["source"] == UNKNOWN and cost["usd"] is not None:
            errors.append(f"{at}: a cost with an unknown source has no dollar figure")
        expected = price_cost(tokens, provider_id, table)
        if table is not None and cost != expected:
            errors.append(
                f"{at}: cost {canonical_json(cost)} differs from the price table's "
                f"{canonical_json(expected)}"
            )


# ---------------------------------------------------------------- community contracts

ENTRY_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
TRUST_LEVELS = ("self-reported", "re-graded", "reproduced", "paddock-run")
#: The levels the main standings, race and entry pages count (CONTRIBUTING.md
#: "Trust levels"); the community board shows every level.
TRUSTED_LEVELS = ("reproduced", "paddock-run")
#: The ``runner`` every harness descriptor of the paddock's own bench names
#: (``scripts/import_eval_bench.py`` writes it).
PADDOCK_BENCH_RUNNER = "agent-os-fleet"
#: Engine maps (reasoning levels) in ladder order; ``default`` is the provider's.
ENGINE_MAPS = (
    "default",
    "minimal",
    "none",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
    "ultra",
)
# Frozen legacy descriptors: these predate briefing and radio provenance. Never
# extend this exception for a new configuration or rewrite an old descriptor.
LEGACY_CONFIG_HASHES = frozenset(
    {
        "sha256:034ed3a1794b154f2a8b7822a6728298c302de53b98f7eb09b24c3e666a85d4a",
        "sha256:3437a9e6d04d0a214fd46efffb53ea7d0617b5d6be8158647856a4e439f4e887",
        "sha256:357da891ff08c6bf2db0dd39cf8a29193f0a35a9929e35d89e40e3a9d6101e30",
        "sha256:b2396403d5070ceacbf491e01a7b44b0ccd37e3755eedcc0154f296e96174b86",
        "sha256:c32a950b903e12ba3399458aa509c8f02518f8cc08a9afc4c7f853b77534b054",
        "sha256:cb391ae903fcddac1aa7d7db54bd6a8d713c0f3ac635d5d31188d87500640832",
        "sha256:da41c66ef7d982fd474eeb1f21329b5d88f6e4f9b268a552d125c22703a57066",
        "sha256:ecb67e4e298da26d48499874b7ebaf6cf9f5741aefb7786700e6ac3b4337b465",
    }
)


def valid_id(value: Any) -> bool:
    return isinstance(value, str) and ENTRY_ID.fullmatch(value) is not None


def _choice(value: Any, choices: Iterable[str]) -> bool:
    return isinstance(value, str) and value in choices


def _sha(value: Any) -> bool:
    return isinstance(value, str) and CONFIG_HASH.fullmatch(value) is not None


def check_identity(run: Mapping[str, Any]) -> tuple:
    """The four fields identifying one published grading."""
    return tuple(run.get(key) for key in ("run_id", "task", "task_version", "attempt"))


def matching_checks(record: Mapping[str, Any], run: Mapping[str, Any]) -> bool:
    """Only the same grading, with a measured score, can supply checkpoints."""
    if "checks" in record or check_identity(record) != check_identity(run):
        return False
    checks = run.get("checks")
    if not isinstance(checks, list) or not checks:
        return False
    errors: list[str] = []
    _validate_checks("companion", checks, errors)
    if errors:
        return False
    score = record.get("score")
    return (
        isinstance(score, (int, float))
        and not isinstance(score, bool)
        and abs(sum(c["ok"] for c in checks) / len(checks) - score) <= 5e-5
    )


def _validate_checks(at: str, checks: Any, errors: list[str]) -> None:
    if not isinstance(checks, list):
        errors.append(f"{at}: checks must be a list")
        return
    names = set()
    for check in checks:
        if not _keys(f"{at}: check", check, {"name", "ok", "required"}, errors):
            continue
        if (
            not _text(check["name"])
            or not isinstance(check["ok"], bool)
            or not isinstance(check["required"], bool)
        ):
            errors.append(f"{at}: check needs a name and boolean ok/required")
        elif check["name"] in names:
            errors.append(f"{at}: duplicate check name")
        else:
            names.add(check["name"])


def _validate_pin(
    at: str, value: Any, errors: list[str], *, track: bool = False
) -> None:
    keys = {"repository", "commit"} | (
        {"path", "task_version", "sha256"} if track else set()
    )
    if not _keys(at, value, keys, errors):
        return
    repository = value["repository"]
    try:
        parsed = urlsplit(repository) if isinstance(repository, str) else None
        valid_url = bool(
            parsed
            and parsed.scheme == "https"
            and parsed.hostname
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
            and not any(c.isspace() for c in repository)
        )
    except ValueError:
        valid_url = False
    if not valid_url:
        errors.append(
            f"{at}: repository must be an HTTPS URL without credentials, query or fragment"
        )
    if not isinstance(value["commit"], str) or not re.fullmatch(
        r"[0-9a-f]{40}", value["commit"]
    ):
        errors.append(f"{at}: commit must be 40 lowercase hex characters")
    if track:
        path = value["path"]
        if (
            not isinstance(path, str)
            or not path
            or path.startswith("/")
            or "\\" in path
            or any(
                part in ("", ".", "..", "expected", "hidden")
                for part in path.split("/")
            )
            or not path.endswith("/track.toml")
        ):
            errors.append(f"{at}: path must be a relative public track.toml path")
        if not (_is_count(value["task_version"]) and value["task_version"] >= 1):
            errors.append(f"{at}: task_version must be positive")
        if not _sha(value["sha256"]):
            errors.append(f"{at}: sha256 must be sha256:<64 hex> of track.toml bytes")


def read_toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ResultsError(f"{path.name}: cannot read TOML") from exc


def descriptor_hash_matches(descriptor: Mapping[str, Any], key: Any) -> bool:
    try:
        json.dumps(descriptor, allow_nan=False)
        return config_hash(descriptor) == key
    except (TypeError, ValueError):
        # TOML supports dates and infinities; a descriptor must be finite JSON.
        return False


def validate_entry(raw: Any, *, root: Path = MODULE_ROOT) -> list[str]:
    """Validate one setup sheet, including the canonical descriptor hash."""
    errors: list[str] = []
    if not _keys(
        "entry",
        raw,
        {
            "id",
            "display_name",
            "team",
            "livery",
            "driver",
            "car",
            "tires",
            "briefing",
            "radio",
        },
        errors,
    ):
        return errors
    if not valid_id(raw["id"]):
        errors.append("entry: id must be lowercase letters, digits and hyphens")
    if not _text(raw["display_name"]):
        errors.append("entry: display_name is required")
    if not isinstance(raw["team"], str) or not re.fullmatch(
        r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", raw["team"]
    ):
        errors.append("entry: team must be a GitHub user or organisation")
    livery = raw["livery"]
    if _keys(
        "entry.livery",
        livery,
        {"number"} | ({"colour"} & livery.keys())
        if isinstance(livery, dict)
        else {"number"},
        errors,
    ):
        if not (_is_count(livery["number"]) and 1 <= livery["number"] <= 99):
            errors.append("entry.livery: number must be 1 to 99")
        if "colour" in livery:
            tokens = json.loads((root / "design" / "tokens.json").read_text())
            if not _choice(
                livery["colour"],
                [name for name in tokens["color"] if name.startswith("car-")],
            ):
                errors.append("entry.livery: colour must name a car-* livery token")
    driver = raw["driver"]
    if _keys("entry.driver", driver, {"provider_id", "engine_map"}, errors):
        if not isinstance(driver["provider_id"], str) or not PROVIDER_ID.fullmatch(
            driver["provider_id"]
        ):
            errors.append("entry.driver: provider_id must look like provider/model")
        if not _choice(driver["engine_map"], ENGINE_MAPS):
            errors.append(
                "entry.driver: engine_map must be a reasoning level or default"
            )
    car = raw["car"]
    if _keys(
        "entry.car", car, {"harness", "version", "descriptor", "config_hash"}, errors
    ):
        if not _text(car["harness"]) or not _text(car["version"]):
            errors.append("entry.car: harness and version (or unrecorded) are required")
        descriptor = car["descriptor"]
        if not isinstance(descriptor, dict) or not descriptor_hash_matches(
            descriptor, car["config_hash"]
        ):
            errors.append("entry.car: config_hash disagrees with descriptor")
        elif descriptor.get("harness") != car["harness"]:
            errors.append("entry.car: descriptor harness disagrees")
        elif car["config_hash"] not in LEGACY_CONFIG_HASHES:
            if (
                descriptor.get("briefing") != raw["briefing"]
                or descriptor.get("radio") != raw["radio"]
            ):
                errors.append(
                    "entry.car: new descriptors must include the exact briefing and radio"
                )
            if raw["briefing"] == {"kind": "unrecorded"} or raw["radio"] == {
                "status": "unrecorded"
            }:
                errors.append(
                    "entry: unrecorded briefing/radio is only for legacy descriptors"
                )
    tires = raw["tires"]
    if isinstance(tires, dict) and set(tires) == {"lock"}:
        lock = tires["lock"]
        if not isinstance(lock, str) or not re.fullmatch(
            r"locks/[a-z0-9-]+\.lock\.json", lock
        ):
            errors.append("entry.tires: lock must be locks/<name>.lock.json")
        else:
            try:
                _validate_tool_surface(json.loads((root / lock).read_text()), errors)
            except (OSError, ValueError):
                errors.append("entry.tires: lock cannot be read")
    else:
        _validate_tool_surface(tires, errors)
    briefing = raw["briefing"]
    if briefing not in ({"kind": "vendor-default"}, {"kind": "unrecorded"}):
        if _keys("entry.briefing", briefing, {"sha256", "summary"}, errors):
            if (
                not _sha(briefing["sha256"])
                or not _text(briefing["summary"])
                or "\n" in briefing["summary"]
            ):
                errors.append(
                    "entry.briefing: needs sha256 and one-line public summary"
                )
    radio = raw["radio"]
    if radio != {"status": "unrecorded"}:
        if _keys("entry.radio", radio, {"skills"}, errors):
            if not isinstance(radio["skills"], list):
                errors.append("entry.radio: skills must be a list")
            else:
                for skill in radio["skills"]:
                    if (
                        not isinstance(skill, dict)
                        or set(skill) not in ({"name", "version"}, {"name", "sha256"})
                        or not _text(skill.get("name"))
                        or ("version" in skill and not _text(skill["version"]))
                        or ("sha256" in skill and not _sha(skill["sha256"]))
                    ):
                        errors.append(
                            "entry.radio: each skill needs name and version or sha256"
                        )
    if (
        isinstance(car, dict)
        and _sha(car.get("config_hash"))
        and car["config_hash"] in LEGACY_CONFIG_HASHES
    ):
        if briefing != {"kind": "unrecorded"} or radio != {"status": "unrecorded"}:
            errors.append(
                "entry: legacy descriptors require unrecorded briefing and radio"
            )
    return errors


def _validate_tool_surface(raw: Any, errors: list[str]) -> None:
    if _keys("entry.tires", raw, {"schema", "agent", "tools"}, errors):
        tools = raw["tools"]
        if (
            raw["schema"] != "gym-tool-surface-lock/v1"
            or not _text(raw["agent"])
            or not isinstance(tools, list)
            or any(not _text(tool) for tool in tools)
        ):
            errors.append("entry.tires: invalid tool-surface lock")


def entry_matches(entry: Mapping[str, Any], record: Mapping[str, Any]) -> bool:
    return (
        entry["driver"]["provider_id"] == record["model"]["provider_id"]
        and entry["driver"]["engine_map"] == (record["model"]["reasoning"] or "default")
        and entry["car"]["config_hash"] == record["harness"]["config_hash"]
        and entry["car"]["harness"] == record["harness"]["name"]
    )


def load_entries(results_dir: Path, errors: list[str]) -> dict[str, Any]:
    entries = {}
    for path in sorted((results_dir / "entries").glob("*.toml")):
        try:
            raw = read_toml(path)
            problems = validate_entry(raw, root=results_dir.parent)
            errors.extend(f"entries/{path.name}: {problem}" for problem in problems)
            if not problems:
                if raw["id"] != path.stem:
                    errors.append(f"entries/{path.name}: filename must match id")
                entries[raw["id"]] = raw
        except ResultsError as exc:
            errors.append(str(exc))
    return entries


def validate_trust(raw: Any, documents: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    if not _keys("meta/trust.json", raw, {"schema", "documents"}, errors):
        return errors
    if raw["schema"] != "paddock-trust/v1" or not isinstance(raw["documents"], dict):
        return ["meta/trust.json: invalid schema or documents mapping"]
    for name, trust in raw["documents"].items():
        at = f"meta/trust.json: {name}"
        if name not in documents:
            errors.append(f"{at}: unknown results document")
        if not _keys(at, trust, {"level", "evidence", "sign_off"}, errors):
            continue
        if not _choice(trust["level"], TRUST_LEVELS):
            errors.append(f"{at}: invalid trust level")
        evidence = trust["evidence"]
        if not isinstance(evidence, list) or any(
            not isinstance(item, str) or not valid_fairness_source(item)
            for item in evidence
        ):
            errors.append(
                f"{at}: evidence must be a list of public evidence references"
            )
        if trust["sign_off"] is not None and not _text(trust["sign_off"]):
            errors.append(f"{at}: sign_off must be text or null")
        if trust["level"] != "self-reported" and (
            not evidence or not _text(trust["sign_off"])
        ):
            errors.append(
                f"{at}: elevated trust requires evidence and maintainer sign_off"
            )
    return errors


def paddock_bench(document: Mapping[str, Any]) -> bool:
    """True for a document the paddock's own bench produced.

    Read from provenance, not the filename: no ``source.fork``, no record
    pinned to an external track, and every harness descriptor names the
    paddock bench runner. A submitter can write those fields, so maintainers
    check them when reviewing a results pull request, and ``meta/trust.json``
    overrides the default for any document it names.
    """
    configs = document["harness_configs"]
    return (
        "fork" not in document["source"]
        and bool(configs)
        and all(
            isinstance(descriptor, dict)
            and descriptor.get("runner") == PADDOCK_BENCH_RUNNER
            for descriptor in configs.values()
        )
        and not any("track" in record for record in document["records"])
    )


def document_trust(
    name: str, document: Mapping[str, Any], trust: Mapping[str, Any]
) -> tuple[str, str]:
    """``(level, origin)`` for one results document.

    ``meta/trust.json`` decides when it names the document (origin
    ``trust.json``). Otherwise the paddock's own bench is ``paddock-run``
    (origin ``paddock-bench``) and every other document, fork and community
    submissions included, is ``self-reported`` (origin ``default``).
    """
    named = (trust.get("documents") or {}).get(name)
    if isinstance(named, dict) and named.get("level") in TRUST_LEVELS:
        return named["level"], "trust.json"
    if paddock_bench(document):
        return "paddock-run", "paddock-bench"
    return "self-reported", "default"


def _load_gym() -> None:
    if "gym" not in sys.modules:
        package_dir = MODULE_ROOT / "lib" / "python" / "gym"
        spec = importlib.util.spec_from_file_location(
            "gym",
            package_dir / "__init__.py",
            submodule_search_locations=[str(package_dir)],
        )
        if spec is None or spec.loader is None:
            raise ResultsError("cannot load gym contracts")
        package = importlib.util.module_from_spec(spec)
        sys.modules["gym"] = package
        try:
            spec.loader.exec_module(package)
        except Exception:
            sys.modules.pop("gym", None)
            raise


def _task_records(
    task: Any, records: Iterable[Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    # External pins never silently pool with a local task sharing the same id.
    return [
        record
        for record in records
        if "track" not in record
        and record["task"] == task.id
        and record["suite"] == task.suite
        and record["task_version"] == task.task_version
    ]


def validate_track(
    task_dir: Path,
    records: Iterable[Mapping[str, Any]] = (),
    *,
    infographic_ids: Mapping[str, str] | None = None,
) -> tuple[list[str], list[str]]:
    """Validate authored fields only; never execute or inspect verifier source."""
    _load_gym()
    from gym.schema import load_task, TaskSchemaError

    errors: list[str] = []
    warnings: list[str] = []
    try:
        task = load_task(task_dir)
        card = read_toml(task_dir / "track.toml")
    except (ResultsError, TaskSchemaError, OSError):
        return ["cannot read task.toml or track.toml"], warnings
    if not _keys(
        "track",
        card,
        {"name", "pitch", "challenge", "infographic", "checkpoints"}
        | ({"briefing"} & card.keys()),
        errors,
    ):
        return errors, warnings
    for key in ("name", "pitch", "infographic"):
        if not _text(card[key]) or "\n" in card[key]:
            errors.append(f"track: {key} must be one line of public text")
    if card["challenge"] != task.suite:
        errors.append("track: challenge must equal task suite")
    if (
        infographic_ids
        and task.suite in infographic_ids
        and card["infographic"] != infographic_ids[task.suite]
    ):
        errors.append("track: existing challenge must reuse its infographic id")
    if "briefing" in card and _keys(
        "track.briefing", card["briefing"], {"show"}, errors
    ):
        if not _choice(card["briefing"]["show"], ("full", "excerpt", "none")):
            errors.append("track.briefing: show must be full, excerpt or none")
    rows = [row for row in _task_records(task, records) if "checks" in row]
    names = {check["name"] for row in rows for check in row.get("checks", [])}
    if not rows:
        warnings.append("checkpoints unverified")
    checkpoints = card["checkpoints"]
    if not isinstance(checkpoints, list):
        errors.append("track: checkpoints must be a list")
        return errors, warnings
    seen = set()
    for checkpoint in checkpoints:
        if not _keys(
            "track.checkpoint",
            checkpoint,
            {"check", "label", "disclose"}
            | (
                {"about"} & checkpoint.keys()
                if isinstance(checkpoint, Mapping)
                else set()
            ),
            errors,
        ):
            continue
        check = checkpoint["check"]
        if "about" in checkpoint and not _text(checkpoint["about"]):
            errors.append("track: checkpoint about must be nonempty public text")
        if (
            not _text(check)
            or not _text(checkpoint["label"])
            or "\n" in checkpoint["label"]
        ):
            errors.append("track: checkpoint check and plain label are required")
            continue
        if check in seen:
            errors.append("track: duplicate checkpoint")
        seen.add(check)
        if not _choice(checkpoint["disclose"], ("label", "count", "hidden")):
            errors.append("track: disclose must be label, count or hidden")
        if rows and check not in names:
            errors.append(
                f"track: checkpoint {check!r} is not recorded for this task version"
            )
    return errors, warnings


#: CONTRIBUTING.md difficulty bands: a pass rate at or above the first edge is
#: 1, ..., below the last edge is 5. Fewer counted runs than the minimum: null.
DIFFICULTY_EDGES = (0.9, 0.75, 0.6, 0.4)
DIFFICULTY_MIN_RUNS = 10
#: Docs fact checks name the facts a document must hold; never disclose them.
FACT_CHECK_PREFIX = "fact:"


def difficulty(passed: int, n: int) -> int | None:
    """The 1-to-5 difficulty band for ``passed`` of ``n`` counted runs."""
    if n < DIFFICULTY_MIN_RUNS:
        return None
    return 1 + sum(passed / n < edge for edge in DIFFICULTY_EDGES)


def disclosure(checkpoint: Mapping[str, Any]) -> str:
    """How a track-card checkpoint may be shown: ``label``, ``count`` or ``hidden``.

    A docs fact check is at most ``count`` whatever the card says: its name
    can reveal a required fact.
    """
    if checkpoint["disclose"] == "label" and str(checkpoint["check"]).startswith(
        FACT_CHECK_PREFIX
    ):
        return "count"
    return checkpoint["disclose"]


def retirement(
    record: Mapping[str, Any], checkpoints: Sequence[Mapping[str, Any]]
) -> int | None:
    """Card index of the first failed required checkpoint, or None.

    None also when the record carries no ``checks``; tell the two apart with
    ``"checks" in record``.
    """
    checks = {check["name"]: check for check in record.get("checks", [])}
    for index, checkpoint in enumerate(checkpoints):
        check = checks.get(checkpoint["check"])
        if check and check["required"] and not check["ok"]:
            return index
    return None


def checkpoint_summary(
    checkpoints: Sequence[Mapping[str, Any]],
    records: Iterable[Mapping[str, Any]],
    *,
    names_from: Iterable[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Disclosed checkpoint clear rates, the "N more checks" count and retirements.

    ``records`` are the counted runs of one race. Only ``label`` checkpoints
    are named; ``count`` checkpoints and recorded checks the card does not list
    add to ``more_checks``; ``hidden`` ones are omitted. Retirements key a
    disclosed checkpoint by its 1-based card position and pool the rest under
    ``undisclosed``; a run without ``checks`` counts as unrecorded. Unlisted
    check names come from ``names_from`` when given (``track_facts`` passes
    every record of the task version), else from ``records``.
    """
    rows = list(records)
    shown = []
    more = 0
    for index, checkpoint in enumerate(checkpoints):
        level = disclosure(checkpoint)
        if level == "hidden":
            continue
        if level == "count":
            more += 1
            continue
        recorded = [
            check["ok"]
            for row in rows
            for check in row.get("checks", [])
            if check["name"] == checkpoint["check"]
        ]
        shown.append(
            {
                "position": index + 1,
                "label": checkpoint["label"],
                "recorded": len(recorded),
                "clear_rate": sum(recorded) / len(recorded) if recorded else None,
            }
        )
    listed = {checkpoint["check"] for checkpoint in checkpoints}
    unlisted = {
        check["name"]
        for row in (rows if names_from is None else names_from)
        for check in row.get("checks", [])
    } - listed
    retirements: Counter[str] = Counter()
    unrecorded = 0
    for row in rows:
        if not row.get("checks"):
            unrecorded += 1
            continue
        index = retirement(row, checkpoints)
        if index is not None:
            disclosed = disclosure(checkpoints[index]) == "label"
            retirements[str(index + 1) if disclosed else "undisclosed"] += 1
    return {
        "checkpoints": shown,
        "more_checks": more + len(unlisted),
        "retirements": dict(retirements),
        "retirement_unrecorded": unrecorded,
    }


#: A track card's ``[briefing] show`` values; a card without one shows ``full``.
BRIEFING_SHOWS = ("full", "excerpt", "none")


def briefing_show(card: Mapping[str, Any]) -> str:
    """How a race's already-public prompt may be presented: ``full``,
    ``excerpt`` or ``none``. A card without ``[briefing]`` (or a task without a
    card) shows ``full``, the documented default; an unknown value shows
    ``none``, the cautious reading of a card ``validate-track`` would refuse.
    """
    briefing = card.get("briefing")
    if briefing is None:
        return "full"
    show = briefing.get("show", "full") if isinstance(briefing, Mapping) else None
    return show if show in BRIEFING_SHOWS else "none"


def public_prompt_path(task_dir: Path, prompt: str = "prompt.md") -> Path:
    """The task's prompt file, refused unless it is a public file of the task:
    inside ``task_dir`` and outside ``expected/`` and ``hidden/``."""
    root = task_dir.resolve()
    path = (task_dir / prompt).resolve()
    if not path.is_relative_to(root) or {"expected", "hidden"} & set(
        path.relative_to(root).parts
    ):
        raise ResultsError("prompt must be a public task file")
    return path


def track_conditions() -> dict[str, Any]:
    """The sealed circuit ``track-facts`` reports: the standalone runner's
    defaults for CPU, memory, processes, time, root, tmpfs, capabilities and
    network. They are the same for every local task."""
    _load_gym()
    from gym.standalone import (
        DEFAULT_CPUS,
        DEFAULT_MEMORY_MB,
        DEFAULT_NETWORK,
        DEFAULT_PIDS_LIMIT,
        DEFAULT_TIMEOUT_SECONDS,
    )

    return {
        "cpus": DEFAULT_CPUS,
        "memory_mb": DEFAULT_MEMORY_MB,
        "pids": DEFAULT_PIDS_LIMIT,
        "time_limit_seconds": DEFAULT_TIMEOUT_SECONDS,
        "read_only_root": True,
        "tmpfs": "/tmp:rw,exec,mode=1777",
        "dropped_capabilities": ["ALL"],
        "network": DEFAULT_NETWORK,
    }


def track_facts(task_dir: Path, results: Results | None = None) -> dict[str, Any]:
    """Public projection for a local task. Only trusted staging code is executed.

    Never serialize task metadata wholesale: enum values, field/verifier
    descriptions, check names and reasons may all contain the answer.
    """
    results = results if results is not None else load_results()
    # Legacy rows cannot establish checkpoint names.
    errors, warnings = validate_track(task_dir, results.records)
    if errors:
        raise ResultsError("\n".join(errors))
    from gym.schema import load_task
    from gym.staging import run_stage_scripts, FIXTURE_MANIFEST_FILENAME

    task = load_task(task_dir)
    card = read_toml(task_dir / "track.toml")
    # The staging helper withholds expected/ and hidden/ from stage scripts.
    with tempfile.TemporaryDirectory(prefix="paddock-track-") as temporary:
        sandbox = Path(temporary)
        try:
            run_stage_scripts(task, sandbox)
            files = [
                path
                for path in sandbox.rglob("*")
                if path.is_file()
                and path.name != FIXTURE_MANIFEST_FILENAME
                and not {"expected", "hidden"}.intersection(
                    path.relative_to(sandbox).parts
                )
            ]
            file_count = len(files)
            line_count = sum(len(path.read_bytes().splitlines()) for path in files)
        except Exception as exc:
            # Stage stderr and filenames are not public output.
            raise ResultsError(
                "track staging failed; inspect trusted staging locally"
            ) from exc
    prompt_path = public_prompt_path(task_dir, task.dispatch.get("prompt", "prompt.md"))
    prompt_words = len(prompt_path.read_text(encoding="utf-8").split())
    rows = _task_records(task, results.records)
    graded = [row for row in rows if included(row)]
    passed = sum(row["verdict"] == PASSED for row in graded)
    stats = checkpoint_summary(card["checkpoints"], graded, names_from=rows)
    totals = {key: sum(row["tokens"][key] or 0 for row in graded) for key in TOKEN_KEYS}
    measured = bool(graded) and all(
        all(row["tokens"][key] is not None for key in TOKEN_KEYS) for row in graded
    )
    total_input = totals["input"] + totals["cache"]
    fuel = {
        "input_per_pass": total_input / passed if measured and passed else None,
        "cached_percent": 100 * totals["cache"] / total_input
        if measured and total_input
        else None,
        "output_per_pass": totals["output"] / passed if measured and passed else None,
    }
    identities = sorted(
        {
            (
                row["model"]["provider_id"],
                row["model"]["reasoning"] or "default",
                row["harness"]["config_hash"],
            )
            for row in rows
        }
    )
    return {
        "schema": "paddock-track-facts/v1",
        "suite": task.suite,
        "task_version": task.task_version,
        "staged": {"files": file_count, "lines": line_count},
        "prompt_words": prompt_words,
        "result_shape": [
            {
                "name": spec.name,
                "type": spec.type,
                **(
                    {
                        "items": [
                            {"name": item.name, "type": item.type}
                            for item in spec.items
                        ]
                    }
                    if spec.items
                    else {}
                ),
            }
            for spec in task.result_schema
        ],
        "expected_tests": task.hidden_tests_expected_tests,
        "conditions": track_conditions(),
        "live": {
            "entries": [
                {"provider_id": model, "engine_map": effort, "config_hash": key}
                for model, effort, key in identities
            ],
            "runs": len(graded),
            "passed": passed,
            "avg_pass_rate": passed / len(graded) if graded else None,
            "difficulty": difficulty(passed, len(graded)),
            "difficulty_reason": "not enough runs"
            if len(graded) < DIFFICULTY_MIN_RUNS
            else None,
            "wilson": list(wilson(passed, len(graded))) if graded else None,
            **stats,
            "fuel": fuel,
        },
        "warnings": warnings,
    }


# ---------------------------------------------------------------- loading


@dataclass
class Results:
    documents: dict[str, dict[str, Any]]
    price_tables: dict[str, PriceTable]
    changelog: list[dict[str, Any]]
    fairness: dict[str, Any]
    records: list[dict[str, Any]] = field(default_factory=list)

    trust: dict[str, Any] = field(default_factory=dict)

    @property
    def generated_at(self) -> str | None:
        return max((doc["date"] for doc in self.documents.values()), default=None)

    def configs(self) -> dict[str, dict[str, Any]]:
        merged: dict[str, dict[str, Any]] = {}
        for document in self.documents.values():
            merged.update(document["harness_configs"])
        return dict(sorted(merged.items()))


def _read_json(path: Path, errors: list[str], label: str) -> Any:
    try:
        return json.loads(read_document_text(path))
    except (OSError, ValueError) as exc:
        errors.append(f"{label}: cannot read: {exc}")
        return None


def result_paths(results_dir: Path) -> list[Path]:
    """Sorted results paths, rejecting two storage forms of the same document."""
    paths = sorted(
        path
        for path in [*results_dir.glob("*.json"), *results_dir.glob("*.json.gz")]
        if not path.name.endswith((".checks.json", ".checks.json.gz"))
    )
    names = {path.name for path in paths}
    duplicates = [
        f"{path.name} and {path.name}.gz: duplicate results document"
        for path in paths
        if path.name.endswith(".json") and path.name + ".gz" in names
    ]
    if duplicates:
        raise ResultsError("\n".join(duplicates))
    return paths


def load_results(results_dir: Path = DEFAULT_RESULTS) -> Results:
    """Load and validate ``results_dir``; raise :class:`ResultsError` listing every problem."""
    errors: list[str] = []
    tables: dict[str, PriceTable] = {}
    for path in sorted((results_dir / "prices").glob("*.json")):
        raw = _read_json(path, errors, f"prices/{path.name}")
        problems = validate_price_table(path.name, raw) if raw is not None else []
        errors.extend(problems)
        if raw is not None and not problems:
            tables[raw["date"]] = PriceTable(raw["date"], raw["models"], raw["note"])
    if not tables:
        errors.append("results/prices/: no valid price table")
    changelog_raw = _read_json(
        results_dir / "meta" / "changelog.json", errors, "meta/changelog.json"
    )
    if changelog_raw is not None:
        errors.extend(validate_changelog(changelog_raw))
    changelog = (
        changelog_raw.get("entries", []) if isinstance(changelog_raw, dict) else []
    )
    if not isinstance(changelog, list):
        changelog = []
    tags = {
        entry["excludes"]
        for entry in changelog
        if isinstance(entry, dict) and _text(entry.get("excludes"))
    }
    fairness = _read_json(
        results_dir / "meta" / "fairness.json", errors, "meta/fairness.json"
    )
    if fairness is not None:
        errors.extend(validate_fairness(fairness))
    documents: dict[str, dict[str, Any]] = {}
    run_ids: Counter[str] = Counter()
    for path in result_paths(results_dir):
        raw = _read_json(path, errors, path.name)
        if raw is None:
            continue
        problems = validate_document(
            path.name, raw, price_tables=tables, exclusion_tags=tags
        )
        errors.extend(problems)
        if not problems:
            documents[path.name] = raw
            run_ids.update(record["run_id"] for record in raw["records"])
    if not documents and not errors:
        errors.append("results/: no results documents")
    errors.extend(
        f"run_id {run_id} appears in {count} records"
        for run_id, count in sorted(run_ids.items())
        if count > 1
    )
    entries = load_entries(results_dir, errors)
    for name, document in documents.items():
        for record in document["records"]:
            if "entry" in record:
                entry = entries.get(record["entry"])
                if entry is None:
                    errors.append(f"{name}: entry {record['entry']!r} does not resolve")
                elif not entry_matches(entry, record):
                    errors.append(
                        f"{name}: entry {record['entry']} disagrees with record model, reasoning or config_hash"
                    )
    trust = {}
    trust_path = results_dir / "meta" / "trust.json"
    if trust_path.exists():
        trust = _read_json(trust_path, errors, "meta/trust.json")
        errors.extend(validate_trust(trust, documents))
    if errors:
        raise ResultsError("\n".join(errors))
    # Companion checks are validated against the immutable grading at load time.
    for name, document in documents.items():
        companion = results_dir / (
            name.removesuffix(".gz").removesuffix(".json") + ".checks.json.gz"
        )
        if not companion.exists():
            companion = companion.with_suffix("")
        if not companion.exists():
            continue
        raw = _read_json(companion, errors, companion.name)
        if (
            not isinstance(raw, dict)
            or raw.get("schema") != 1
            or raw.get("document") != document["id"]
            or not isinstance(raw.get("runs"), list)
        ):
            errors.append(f"{companion.name}: invalid checks companion")
            continue
        by_id = {check_identity(record): record for record in document["records"]}
        seen = set()
        for run in raw["runs"]:
            if not isinstance(run, dict):
                errors.append(f"{companion.name}: invalid run")
                continue
            key = check_identity(run)
            record = by_id.get(key)
            if key in seen or record is None:
                errors.append(f"{companion.name}: duplicate or unmatched run")
            elif "checks" not in record:
                if matching_checks(record, run):
                    record["checks"] = run["checks"]
                else:
                    errors.append(f"{companion.name}: checks disagree with grading")
            seen.add(key)
    if errors:
        raise ResultsError("\n".join(errors))
    records = [
        record for document in documents.values() for record in document["records"]
    ]
    return Results(documents, tables, changelog, fairness or {}, records, trust or {})


def write_document(path: Path, document: Mapping[str, Any]) -> None:
    """Render and atomically write plain JSON or deterministic gzip."""
    write_document_text(path, render_document(document))


def write_document_text(path: Path, text: str) -> None:
    """Atomically write rendered JSON text, compressing for a .json.gz suffix."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as output:
            temporary = Path(output.name)
            if path.name.endswith(".json.gz"):
                with gzip.GzipFile(
                    filename="", mode="wb", fileobj=output, compresslevel=9, mtime=0
                ) as stream:
                    stream.write(text.encode("utf-8"))
            else:
                output.write(text.encode("utf-8"))
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def render_document(document: Mapping[str, Any]) -> str:
    """A results document as deterministic JSON text, one record per line."""
    head = {key: value for key, value in document.items() if key != "records"}
    text = json.dumps(head, indent=2, sort_keys=True, ensure_ascii=False)
    records = ",\n".join(
        "    " + json.dumps(record, sort_keys=True, ensure_ascii=False)
        for record in document["records"]
    )
    # Drop the head's closing "\n}" and append the records, one per line.
    return text[:-2] + ',\n  "records": [\n' + records + "\n  ]\n}\n"


# ---------------------------------------------------------------- aggregation


def included(record: Mapping[str, Any]) -> bool:
    """A record counts in n when no gate excludes it and a verifier graded it."""
    return (
        "track" not in record
        and record["excludedBecause"] is None
        and record["verdict"] in GRADED_VERDICTS
    )


def exclusion_reason(record: Mapping[str, Any]) -> str:
    if "track" in record:
        return "exhibition:external-track"
    return record["excludedBecause"] or f"infra:{record['verdict']}"


def row_key(record: Mapping[str, Any]) -> tuple[str, str, str, str, str]:
    harness, model = record["harness"], record["model"]
    return (
        harness["name"],
        harness["version"] or "",
        harness["config_hash"],
        model["provider_id"],
        model["reasoning"] or "",
    )


def _tokens_total(record: Mapping[str, Any]) -> int | None:
    counts = [record["tokens"][key] for key in TOKEN_KEYS]
    return sum(counts) if all(_is_count(count) for count in counts) else None


def _all_priced(costs: Iterable[Mapping[str, Any]]) -> bool:
    return all(
        cost["source"] in PRICED_SOURCES and _is_number(cost["usd"]) for cost in costs
    )


def _priced_source(costs: Iterable[Mapping[str, Any]]) -> str:
    """The weaker price source among priced ``costs``."""
    return (
        RECONCILED if {cost["source"] for cost in costs} == {RECONCILED} else PUBLISHED
    )


def cost_per_run(records: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Mean cost of one counted run, priced only when every counted run is."""
    costs = [record["cost"] for record in records if included(record)]
    if costs and _all_priced(costs):
        return {
            "usd": round(sum(cost["usd"] for cost in costs) / len(costs), 6),
            "source": _priced_source(costs),
            "reason": None,
        }
    return {
        "usd": None,
        "source": UNKNOWN,
        "reason": "no_runs" if not costs else "not_every_attempt_priced",
    }


def summarize(records: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Pass rate, Wilson interval, mean score, tokens and cost per pass for ``records``."""
    graded = [record for record in records if included(record)]
    n = len(graded)
    passed = sum(record["verdict"] == PASSED for record in graded)
    low, high = wilson(passed, n)
    scores = [record["score"] for record in graded if record["score"] is not None]
    token_totals = [_tokens_total(record) for record in graded]
    measured = sum(total is not None for total in token_totals)
    tokens_per_pass = (
        sum(token_totals) / passed if passed and n and measured == n else None  # type: ignore[arg-type]
    )
    costs = [record["cost"] for record in graded]
    if passed and n and _all_priced(costs):
        cost_per_pass = {
            "usd": round(sum(cost["usd"] for cost in costs) / passed, 6),
            "source": _priced_source(costs),
            "reason": None,
        }
    else:
        cost_per_pass = {
            "usd": None,
            "source": UNKNOWN,
            "reason": "no_passes" if n and not passed else "not_every_attempt_priced",
        }
    excluded = Counter(
        exclusion_reason(record) for record in records if not included(record)
    )
    return {
        "passed": passed,
        "n": n,
        "rate": passed / n if n else None,
        "ci": (low, high),
        "mean_score": sum(scores) / len(scores) if scores else None,
        "tasks": len({record["task"] for record in graded}),
        "tokens_measured": measured,
        "tokens_per_pass": tokens_per_pass,
        "cost_per_pass": cost_per_pass,
        "excluded": dict(sorted(excluded.items())),
    }


def standing_key(row: Mapping[str, Any]) -> tuple:
    """Board order for a :func:`summarize` row carrying its ``key``: pass rate,
    then the Wilson lower bound, then n, best first; unscored rows last."""
    return (
        -row["rate"] if row["rate"] is not None else 1.0,
        -row["ci"][0],
        -row["n"],
        row["key"],
    )


def places(rows: Sequence[Mapping[str, Any]]) -> list[tuple[int | None, bool]]:
    """``(place, tie)`` for each of ``rows``, already in :func:`standing_key` order.

    Competition ranking on the pass rate: rows with an equal ``passed / n``
    share the place of the first of them and are a tie; the next rate takes the
    place after all of them. An unscored row has no place.
    """
    scored = [row for row in rows if row["n"]]
    if any(
        a["passed"] * b["n"] < b["passed"] * a["n"] for a, b in zip(scored, scored[1:])
    ) or any(row["n"] for row in rows[len(scored) :]):
        raise ValueError("places() needs rows in standing_key order")
    out: list[tuple[int | None, bool]] = []
    for row in rows:
        if not row["n"]:
            out.append((None, False))
            continue

        def same(other: Mapping[str, Any]) -> bool:
            return bool(other["n"]) and (
                other["passed"] * row["n"] == row["passed"] * other["n"]
            )

        first = next(i for i, other in enumerate(rows) if same(other))
        out.append((first + 1, sum(same(other) for other in rows) > 1))
    return out


def first_results(
    documents: Mapping[str, Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    """Each identity's first counted result on each race.

    An identity is the triple model, engine map and harness configuration; a
    race is one task at one task version. Documents are taken in name order,
    which is date order (``<date>-<id>.json``); within a document the lowest
    ``attempt`` comes first (a null attempt after numbered ones), then record
    order. Excluded and exhibition records never count, so a later attempt
    stands in only when no earlier one was graded.
    """
    first: dict[tuple, tuple[tuple, Mapping[str, Any]]] = {}
    for position, name in enumerate(sorted(documents)):
        for index, record in enumerate(documents[name]["records"]):
            if not included(record):
                continue
            key = (
                record["model"]["provider_id"],
                record["model"]["reasoning"] or "default",
                record["harness"]["config_hash"],
                record["suite"],
                record["task"],
                record["task_version"],
            )
            attempt = record["attempt"]
            order = (position, attempt is None, attempt or 0, index)
            if key not in first or order < first[key][0]:
                first[key] = (order, record)
    return [record for _, record in sorted(first.values(), key=lambda item: item[0])]


def boards(records: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Per-suite boards. Results compare only within one task version, so a suite's
    records at different task versions form separate boards."""
    grouped: dict[tuple[str, int], list[Mapping[str, Any]]] = defaultdict(list)
    for record in records:
        if "track" not in record:
            grouped[(record["suite"], record["task_version"])].append(record)
    versions_per_suite = Counter(suite for suite, _ in grouped)
    out = []
    for (suite, version), members in sorted(grouped.items()):
        rows: dict[tuple, list[Mapping[str, Any]]] = defaultdict(list)
        for record in members:
            rows[row_key(record)].append(record)
        board_rows = []
        for key, row_records in rows.items():
            summary = summarize(row_records)
            board_rows.append(
                {
                    "key": key,
                    **summary,
                    "windowLimited": any(
                        r.get("windowLimited") for r in row_records if included(r)
                    ),
                }
            )
        board_rows.sort(key=standing_key)
        out.append(
            {
                "suite": suite,
                "task_version": version,
                "split": versions_per_suite[suite] > 1,
                "tasks": sorted({record["task"] for record in members}),
                "rows": board_rows,
            }
        )
    return out


def matrix(records: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Harness configuration x model: per-suite pass counts in each cell."""
    cells: dict[tuple, dict[tuple[str, int], list[Mapping[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    harnesses: set[tuple[str, str, str]] = set()
    models: set[tuple[str, str]] = set()
    for record in records:
        key = row_key(record)
        harness, model = key[:3], key[3:]
        harnesses.add(harness)
        models.add(model)
        cells[(harness, model)][(record["suite"], record["task_version"])].append(
            record
        )
    table = {
        cell: {suite: summarize(members) for suite, members in sorted(by_suite.items())}
        for cell, by_suite in cells.items()
    }
    return {"harnesses": sorted(harnesses), "models": sorted(models), "cells": table}


def discrimination(records: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Per task and version: which combos pass it, and whether it separates them.

    A task discriminates when at least one included attempt passed and at least
    one did not, the rule the calibration reports use.
    """
    grouped: dict[tuple[str, str, int], dict[tuple, list[str]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for record in records:
        if included(record):
            task = (record["suite"], record["task"], record["task_version"])
            grouped[task][row_key(record)].append(record["verdict"])
    out = []
    for (suite, task, version), combos in sorted(grouped.items()):
        verdicts = [verdict for runs in combos.values() for verdict in runs]
        passed = sum(verdict == PASSED for verdict in verdicts)
        out.append(
            {
                "suite": suite,
                "task": task,
                "task_version": version,
                "passed": passed,
                "n": len(verdicts),
                "combos": len(combos),
                "combos_passing": sum(PASSED in runs for runs in combos.values()),
                "discriminates": 0 < passed < len(verdicts),
                "runs": {
                    key: "".join("P" if verdict == PASSED else "F" for verdict in runs)
                    for key, runs in sorted(combos.items())
                },
            }
        )
    return out


def exclusion_counts(records: list[Mapping[str, Any]]) -> Counter[str]:
    return Counter(
        exclusion_reason(record)
        for record in records
        if record["excludedBecause"] is not None or "track" in record
    )


# ---------------------------------------------------------------- run bundles


def records_from_run(
    summary: Mapping[str, Any],
    *,
    bundle_id: str,
    harness: Mapping[str, Any],
    model: Mapping[str, Any],
    paddock_commit: str,
    table: PriceTable | None,
    worker_class: str | None = None,
) -> list[dict[str, Any]]:
    """Convert a single-suite summary, preserving attribution exclusions.

    Only verified cache-inclusive sources on known harnesses with single-model
    usage become disjoint, priceable tokens. Unsupported or unattributable
    aggregates stay null; standalone provenance can verify identity without
    token measurements. Fleet descriptors may name a worker_class distinct
    from their harness CLI name.
    """
    # Load the checkout package directly, as standalone repo scripts do, without
    # changing the interpreter's search path or requiring a package install.
    _load_gym()
    from gym.cost import PRICEABLE_TOKEN_SOURCES, REASONING_INSIDE_OUTPUT
    from gym.metrics import model_matches

    suite = summary["suite"]
    if not _text(suite) or suite == "all":
        raise ResultsError(
            "from-run requires a single suite; mixed-suite 'all' is unsupported"
        )
    requested_model = model["provider_id"]
    requested_class = worker_class or harness["name"]

    def matches(observed: str) -> bool:
        # Native OpenAI telemetry uses bare IDs; other provider routes stay distinct.
        return model_matches(observed, requested_model) or (
            requested_model.startswith("openai/")
            and model_matches(observed, requested_model.removeprefix("openai/"))
        )

    records = []
    for index, cell in enumerate(summary["cells"]):
        metrics = cell.get("metrics") or {}
        provenance = cell.get("execution_provenance") or {}
        observed = metrics.get("observed_models") or {}
        if not isinstance(observed, dict) or any(
            not _is_count(n) for n in observed.values()
        ):
            raise ResultsError(
                f"cells[{index}]: observed_models must map model IDs to token counts"
            )
        mismatch = bool(cell.get("model_mismatch"))
        model_verified = False
        harness_verified = False
        for identity in (metrics.get("majority_model"), provenance.get("model")):
            if _text(identity):
                model_verified = True
                mismatch |= not matches(identity)
        if observed:
            total = sum(observed.values())
            if total > 0:
                model_verified = True
                requested = sum(
                    n for identity, n in observed.items() if matches(identity)
                )
                mismatch |= requested * 2 <= total
        for identity, expected in (
            (metrics.get("worker_class"), requested_class),
            (provenance.get("harness"), harness["name"]),
        ):
            if _text(identity):
                harness_verified = True
                mismatch |= identity != expected
        reasoning_mismatch = bool(cell.get("level_mismatch")) or any(
            _text(level) and level != model["reasoning"]
            for level in (
                cell.get("reasoning_level"),
                cell.get("resolved_reasoning_level"),
                metrics.get("resolved_reasoning_level"),
            )
        )
        verdict = cell["verdict"]
        if not isinstance(verdict, str) or verdict not in VERDICTS:
            raise ResultsError(f"cells[{index}]: verdict is not a gym outcome")
        if mismatch:
            excluded = "infra:model_mismatch"
        elif reasoning_mismatch:
            excluded = "infra:reasoning_mismatch"
        elif verdict in INFRA_VERDICTS:
            excluded = f"infra:{verdict}"
        elif not (model_verified and harness_verified):
            excluded = "infra:attribution_unverified"
        else:
            excluded = None
        total_input = metrics.get("token_usage_input")
        cache = metrics.get("token_usage_cache_read")
        output = metrics.get("token_usage_output")
        sources = metrics.get("token_usage_sources")
        if (
            excluded is None
            and isinstance(sources, list)
            and sources
            and all(
                isinstance(source, str) and source in PRICEABLE_TOKEN_SOURCES
                for source in sources
            )
            and REASONING_INSIDE_OUTPUT.get(
                metrics.get("worker_class") or requested_class
            )
            is True
            and observed
            and all(matches(identity) for identity in observed)
            and _is_count(total_input)
            and _is_count(cache)
            and _is_count(output)
            and cache <= total_input
        ):
            tokens = {"input": total_input - cache, "cache": cache, "output": output}
        else:
            tokens = {"input": None, "cache": None, "output": None}
        wall = metrics.get("wall_seconds")
        run_id = (
            cell.get("launchRequestId") or f"{bundle_id}:{suite}:{cell['task']}:{index}"
        )
        records.append(
            {
                "run_id": run_id,
                "suite": suite,
                "task": cell["task"],
                "task_version": cell.get("task_version") or 1,
                "attempt": cell.get("attempt"),
                "harness": dict(harness),
                "model": dict(model),
                "verdict": verdict,
                "score": cell.get("score"),
                "tokens": tokens,
                "wall_seconds": wall if _is_number(wall) else None,
                "paddock_commit": paddock_commit,
                "excludedBecause": excluded,
                "cost": price_cost(tokens, model["provider_id"], table),
            }
        )
        if "subchecks" in cell:
            checks = cell["subchecks"]
            if not isinstance(checks, list) or any(
                not isinstance(check, dict) for check in checks
            ):
                raise ResultsError(
                    f"cells[{index}]: subchecks must be a list of objects"
                )
            records[-1]["checks"] = [
                {key: check.get(key) for key in ("name", "ok", "required")}
                for check in checks
            ]
            problems: list[str] = []
            _validate_checks(f"cells[{index}]", records[-1]["checks"], problems)
            if problems:
                raise ResultsError("\n".join(problems))
    return records


def _cmd_community(args: argparse.Namespace) -> int:
    results = load_results(args.results)
    if args.command == "track-facts":
        print(json.dumps(track_facts(args.task_dir, results), indent=2))
        return 0
    errors: list[str] = []
    if args.command == "validate-entry":
        paths = args.paths or sorted((args.results / "entries").glob("*.toml"))
        for path in paths:
            raw = read_toml(path)
            problems = validate_entry(raw, root=args.results.parent)
            errors.extend(f"{path.name}: {error}" for error in problems)
            if not problems and raw.get("id") != path.stem:
                errors.append(f"{path.name}: filename must match id")
    else:
        paths = args.task_dirs or [
            path.parent for path in sorted((MODULE_ROOT / "tasks").glob("*/track.toml"))
        ]
        infographic_ids: dict[str, str] = {}
        for path in sorted(
            set((MODULE_ROOT / "tasks").glob("*/track.toml"))
            | {directory / "track.toml" for directory in paths}
        ):
            card = read_toml(path)
            challenge, infographic = card.get("challenge"), card.get("infographic")
            if isinstance(challenge, str) and isinstance(infographic, str):
                if (
                    challenge in infographic_ids
                    and infographic_ids[challenge] != infographic
                ):
                    errors.append(
                        f"{path.parent.name}: challenge has conflicting infographic ids"
                    )
                if challenge not in infographic_ids:
                    infographic_ids[challenge] = infographic
        for path in paths:
            problems, warnings = validate_track(
                path, results.records, infographic_ids=infographic_ids
            )
            errors.extend(f"{path.name}: {error}" for error in problems)
            for warning in warnings:
                print(f"{path.name}: warning: {warning}", file=sys.stderr)
    if errors:
        raise ResultsError("\n".join(errors))
    print(f"{args.command}: valid ({len(paths)} files)")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    try:
        results = load_results(args.results)
    except ResultsError as exc:
        print(f"results/ does not validate:\n{exc}", file=sys.stderr)
        return 1
    print(
        f"results/ is valid: {len(results.documents)} documents, {len(results.records)} records, "
        f"{len(results.price_tables)} price tables"
    )
    return 0


def _cmd_from_run(args: argparse.Namespace) -> int:
    summary = json.loads(args.run.read_text(encoding="utf-8"))
    descriptor = json.loads(args.harness_config.read_text(encoding="utf-8"))
    if (
        not isinstance(descriptor, dict)
        or descriptor.get("reasoning_level") != args.reasoning
    ):
        raise ResultsError(
            "harness descriptor reasoning_level must match --reasoning (null for default)"
        )
    key = config_hash(descriptor)
    tables = {}
    for path in sorted((args.results / "prices").glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        tables[raw["date"]] = PriceTable(raw["date"], raw["models"], raw["note"])
    table_date = args.price_table or max(tables, default=None)
    records = records_from_run(
        summary,
        bundle_id=args.id,
        harness={
            "name": args.harness,
            "version": args.harness_version,
            "config_hash": key,
        },
        model={"provider_id": args.model, "reasoning": args.reasoning},
        worker_class=descriptor.get("worker_class"),
        paddock_commit=args.paddock_commit,
        table=tables.get(table_date) if table_date else None,
    )
    document = {
        "schema": SCHEMA,
        "id": args.id,
        "date": args.date,
        "source": {
            "kind": "run",
            "description": args.description,
            "evidence": args.evidence,
        },
        "price_table": table_date,
        "harness_configs": {key: descriptor},
        "records": records,
    }
    target = args.results / f"{args.date}-{args.id}.json"
    write_document(target, document)
    print(f"Wrote {target} ({len(records)} records)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate", help="validate results/")
    entry_parser = sub.add_parser("validate-entry", help="validate entry setup sheets")
    entry_parser.add_argument("paths", nargs="*", type=Path)
    track_parser = sub.add_parser("validate-track", help="validate public track cards")
    track_parser.add_argument("task_dirs", nargs="*", type=Path)
    facts_parser = sub.add_parser(
        "track-facts", help="print public track facts as JSON (runs trusted staging)"
    )
    facts_parser.add_argument("task_dir", type=Path)
    run = sub.add_parser(
        "from-run", help="write a results document from a run's --json summary"
    )
    run.add_argument("run", type=Path, help="the paddock run --json output")
    run.add_argument("--id", required=True)
    run.add_argument("--date", required=True)
    run.add_argument(
        "--harness", required=True, help="harness CLI name, e.g. claude-code"
    )
    run.add_argument(
        "--harness-version", required=True, help="the CLI's --version output"
    )
    run.add_argument(
        "--harness-config",
        type=Path,
        required=True,
        help="JSON descriptor of the configuration",
    )
    run.add_argument(
        "--model", required=True, help="provider id, e.g. anthropic/claude-opus-5-5"
    )
    run.add_argument("--reasoning", default=None)
    run.add_argument("--paddock-commit", required=True)
    run.add_argument(
        "--price-table", default=None, help="price table date (default: newest)"
    )
    run.add_argument("--description", required=True)
    run.add_argument("--evidence", required=True, help="the reproduction command")
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            return _cmd_validate(args)
        if args.command == "from-run":
            return _cmd_from_run(args)
        return _cmd_community(args)
    except ResultsError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
