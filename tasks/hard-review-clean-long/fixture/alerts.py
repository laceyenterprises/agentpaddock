"""Alert records shared by the notifier and the quiet-hours digest."""

from __future__ import annotations

import time
from dataclasses import dataclass

# Ordered from least to most severe.
SEVERITIES = ("info", "warning", "critical")
SEVERITY_RANK = {severity: rank for rank, severity in enumerate(SEVERITIES)}


class AlertError(ValueError):
    """An alert is malformed."""


@dataclass(frozen=True)
class Alert:
    source: str
    key: str
    severity: str
    text: str
    raised_at: float

    def __post_init__(self) -> None:
        for value in (self.source, self.key, self.severity, self.text):
            if not isinstance(value, str):
                raise AlertError("alert fields must be strings")
            try:
                value.encode("utf-8")
            except UnicodeEncodeError as error:
                raise AlertError("alert fields must be valid Unicode") from error
        if self.severity not in SEVERITIES:
            raise AlertError(f"unknown severity {self.severity!r}")
        if not self.source or not self.key:
            raise AlertError("alerts need a source and a key")
        if isinstance(self.raised_at, bool) or not isinstance(
            self.raised_at, (int, float)
        ):
            raise AlertError("raised_at must be a numeric timestamp")
        try:
            time.gmtime(self.raised_at)
        except (OverflowError, OSError, ValueError) as error:
            raise AlertError(
                "raised_at must be a representable UTC timestamp"
            ) from error

    @property
    def critical(self) -> bool:
        return self.severity == "critical"

    def to_record(self) -> dict[str, object]:
        return {
            "source": self.source,
            "key": self.key,
            "severity": self.severity,
            "text": self.text,
            "raised_at": self.raised_at,
        }

    @classmethod
    def from_record(cls, record: dict) -> Alert:
        return cls(**record)


def alert_body(alert: Alert) -> tuple[str, str]:
    """Render the location and text without control characters or embedded line breaks."""
    source, key, text = (
        "".join(c if c.isprintable() and c != "\\" else repr(c)[1:-1] for c in field)
        for field in (alert.source, alert.key, alert.text)
    )
    return f"{source}/{key}", text


def format_alert(alert: Alert) -> str:
    stamp = time.strftime("%H:%M:%S", time.gmtime(alert.raised_at))
    location, text = alert_body(alert)
    return f"[{alert.severity}] {location} {stamp}Z: {text}"
