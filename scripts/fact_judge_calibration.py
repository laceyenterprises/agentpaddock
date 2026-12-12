#!/usr/bin/env python3
"""Measure fact appeal decisions against a locally labeled JSON-lines corpus."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib/python"))

from gym import grader, host_services, hosts, outcomes  # noqa: E402
from gym.fact_judge import CACHE_NAME, appeal_missing_facts, eligible_judges  # noqa: E402
from gym.suite import default_tasks_dir, discover_tasks  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("--tasks-dir", type=Path, default=default_tasks_dir())
    args = parser.parse_args(argv)

    total = false_upgrades = missed_upgrades = 0
    try:
        tasks = {task.id: task for task in discover_tasks(args.tasks_dir, suite="docs")}
        fact_specs = {}
        host = host_services.current()
        judges = host.fact_judges()
        if not eligible_judges(judges):
            raise ValueError(
                "calibration requires identified fact judges from at least two vendors"
            )
        cache = host.data_dir() / CACHE_NAME
        with args.corpus.open(encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                    task = tasks[row["task"]]
                    version = row["task_version"]
                    fact = row["fact"]
                    document = row["document"]
                    expected = row["expected"]
                    if type(version) is not int or version != task.task_version:
                        raise ValueError(
                            f"{task.id} requires task version {task.task_version}"
                        )
                    if not isinstance(document, str) or type(expected) is not bool:
                        raise ValueError("expected document text and a boolean label")
                    if task.id not in fact_specs:
                        fact_specs[task.id] = grader.document_fact_specs(task)
                    spec = fact_specs[task.id][fact]
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError(f"corpus line {line_number}: {exc}") from exc

                # Isolate the named fact's appeal from stylistic and adjacent checks.
                reason = f"missing fact: {fact}"
                appeal = appeal_missing_facts(
                    task_id=task.id,
                    task_version=version,
                    outcome=outcomes.FAILED,
                    reason=reason,
                    subchecks=[
                        {
                            "name": f"fact:{fact}",
                            "required": True,
                            "ok": False,
                            "reason": reason,
                        }
                    ],
                    required_facts={fact: spec},
                    document=document,
                    judges=judges,
                    cache_path=cache,
                )
                upgraded = appeal.outcome == outcomes.PASSED
                total += 1
                if upgraded and not expected:
                    false_upgrades += 1
                    print(f"False upgrade on line {line_number} ({task.id}, {fact})")
                elif expected and not upgraded:
                    missed_upgrades += 1
                    print(f"Missed upgrade on line {line_number} ({task.id}, {fact})")
    except (
        OSError,
        ValueError,
        grader.GraderError,
        host_services.HostServiceError,
        hosts.RunnerResolutionError,
    ) as exc:
        parser.error(str(exc))

    print(f"Agreement {total - false_upgrades - missed_upgrades}/{total}")
    print(f"False upgrades {false_upgrades}")
    print(f"Missed upgrades {missed_upgrades}")
    return int(false_upgrades > 0)


if __name__ == "__main__":
    raise SystemExit(main())
