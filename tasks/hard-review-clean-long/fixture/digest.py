"""The quiet-hours digest: alerts held back for one summary message."""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from alerts import SEVERITIES, SEVERITY_RANK, Alert, alert_body

# The digest lists at most this many alerts; the rest are counted.
MAX_LISTED = 20


class DigestStateError(ValueError):
    """The saved digest cannot be decoded."""


class Digest:
    """Alerts held during quiet hours, persisted so a restart does not lose them.

    The state file is replaced atomically on every change. ``tempfile.mkstemp``
    creates the replacement 0600 and ``os.replace`` keeps that mode, so the
    file stays operator-only.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._pending: list[Alert] = self._load()
        self._flushing = False

    def __len__(self) -> int:
        return len(self._pending)

    def _load(self) -> list[Alert]:
        try:
            pending = json.loads(self.path.read_text(encoding="utf-8"))["pending"]
            if not isinstance(pending, list):
                raise ValueError("pending must be a list")
            return [Alert.from_record(record) for record in pending]
        except FileNotFoundError:
            return []
        except (KeyError, TypeError, ValueError, RecursionError) as error:
            raise DigestStateError(
                f"invalid digest state in {self.path}: {error}"
            ) from error

    def _save(self, pending: list[Alert]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=self.path.parent, prefix=".digest-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(
                    {"pending": [alert.to_record() for alert in pending]},
                    handle,
                    indent=2,
                    sort_keys=True,
                )
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self.path)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temp)
            raise
        self._pending = pending

    def add(self, alert: Alert) -> None:
        self._save([*self._pending, alert])

    def snapshot(self) -> tuple[Alert, ...]:
        return tuple(self._pending)

    def render(self) -> str:
        """The digest text: counts by severity, then alerts most severe first, oldest first."""
        counts = Counter(alert.severity for alert in self._pending)
        ordered = sorted(
            self._pending,
            key=lambda alert: (-SEVERITY_RANK[alert.severity], alert.raised_at),
        )
        lines = [f"Quiet-hours digest: {len(ordered)} alerts held"]
        lines.append(
            ", ".join(
                f"{counts[severity]} {severity}"
                for severity in reversed(SEVERITIES)
                if counts[severity]
            )
        )
        for alert in ordered[:MAX_LISTED]:
            location, text = alert_body(alert)
            lines.append(f"- [{alert.severity}] {location}: {text}")
        hidden = len(ordered) - MAX_LISTED
        if hidden > 0:
            lines.append(f"... and {hidden} more")
        return "\n".join(lines)

    def flush(self, send: Callable[[str], None]) -> int:
        """Send a snapshot and remove just that prefix after a successful send."""
        flushed = len(self._pending)
        if not flushed or self._flushing:
            return 0
        self._flushing = True
        try:
            send(self.render())
            # The sender can queue further alerts on this digest.
            self._save(self._pending[flushed:])
        finally:
            self._flushing = False
        return flushed
