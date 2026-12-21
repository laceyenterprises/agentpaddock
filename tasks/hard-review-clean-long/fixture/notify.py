"""Alert notifications: deduplicate, rate-limit, and hold non-critical alerts in quiet hours."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from alerts import Alert, format_alert
from digest import Digest
from quiet_hours import QuietHours

LOGGER = logging.getLogger(__name__)

Send = Callable[[str], None]
DedupeKey = tuple[str, str, str, str, str]

# An alert identical to one sent or held within this many seconds is suppressed.
DEDUPE_SECONDS = 600
RATE_LIMIT_PER_MINUTE = 20
DIGEST_FILE = "quiet-hours-digest.json"


def dedupe_key(alert: Alert) -> DedupeKey:
    """Identity of an alert for deduplication: its source, key, severity and text."""
    fields = (alert.source, alert.key, alert.severity, alert.text)
    fingerprint = hashlib.sha1(
        json.dumps(fields).encode(), usedforsecurity=False
    ).hexdigest()
    return (fingerprint, *fields)


class Notifier:
    """Route alerts: send, hold for the quiet-hours digest, suppress or drop.

    Quiet hours and the rate limit never apply to critical alerts.
    Duplicates are suppressed at every severity.
    """

    def __init__(
        self,
        send: Send,
        digest: Digest,
        quiet: QuietHours | None,
        *,
        rate_limit_per_minute: int = RATE_LIMIT_PER_MINUTE,
        clock: Callable[[], float] = time.time,
        elapsed: Callable[[], float] = time.monotonic,
    ) -> None:
        self._send = send
        self._digest = digest
        self._quiet = quiet
        self._rate_limit = rate_limit_per_minute
        self._clock = clock
        self._elapsed = elapsed
        self._sent_at: deque[float] = deque()
        self._last_seen: dict[DedupeKey, float] = {}
        self._sending = False
        self.dropped = 0

    def in_quiet_hours(self, now: float) -> bool:
        if self._quiet is None:
            return False
        return self._quiet.contains(datetime.fromtimestamp(now, tz=timezone.utc))

    def _duplicate(self, key: DedupeKey, now: float) -> bool:
        last = self._last_seen.get(key)
        return last is not None and now - last < DEDUPE_SECONDS

    def _rate_limited(self, now: float) -> bool:
        """Sliding one-minute window over non-critical sends."""
        while self._sent_at and now - self._sent_at[0] >= 60:
            self._sent_at.popleft()
        return len(self._sent_at) >= self._rate_limit

    def notify(self, alert: Alert) -> str:
        """Route ``alert``; return "sent", "held", "duplicate" or "dropped"."""
        self._check_reentry()
        now = self._elapsed()
        key = dedupe_key(alert)
        if self._duplicate(key, now):
            return "duplicate"
        if alert.critical:
            self._deliver(alert)
            self._last_seen[key] = self._elapsed()
            return "sent"
        if self.in_quiet_hours(self._clock()):
            self._digest.add(alert)
            self._last_seen[key] = self._elapsed()
            return "held"
        if self._rate_limited(now):
            self.dropped += 1
            LOGGER.warning(
                "notify.rate_limited source=%r key=%r", alert.source, alert.key
            )
            return "dropped"
        self._deliver(alert)
        now = self._elapsed()
        self._sent_at.append(now)
        self._last_seen[key] = now
        return "sent"

    def _deliver(self, alert: Alert) -> None:
        try:
            self._send_message(format_alert(alert))
        except Exception:
            LOGGER.exception(
                "notify.send_failed source=%r key=%r", alert.source, alert.key
            )
            raise

    def _check_reentry(self) -> None:
        if self._sending:
            raise RuntimeError("the sender cannot re-enter notifier delivery")

    def _send_message(self, text: str) -> None:
        self._sending = True
        try:
            self._send(text)
        finally:
            self._sending = False

    def notify_many(self, alerts: list[Alert]) -> dict[str, int]:
        outcomes: dict[str, int] = {}
        for alert in alerts:
            outcome = self.notify(alert)
            outcomes[outcome] = outcomes.get(outcome, 0) + 1
        return outcomes

    def tick(self) -> int:
        """Send the held digest outside quiet hours and return its alert count."""
        self._check_reentry()
        self.forget_expired()
        if self.in_quiet_hours(self._clock()) or not len(self._digest):
            return 0
        batch = self._digest.snapshot()

        def deliver(text: str) -> None:
            self._send_message(text)
            now = self._elapsed()
            self._last_seen.update((dedupe_key(alert), now) for alert in batch)

        return self._digest.flush(deliver)

    def forget_expired(self) -> int:
        """Drop dedupe entries older than the dedupe window; return how many were dropped."""
        now = self._elapsed()
        expired = [
            key for key, seen in self._last_seen.items() if now - seen >= DEDUPE_SECONDS
        ]
        for key in expired:
            del self._last_seen[key]
        return len(expired)


def build_notifier(send: Send, state_dir: Path, window: str, zone: str) -> Notifier:
    """Wire a Notifier from operator settings (quiet-hours window and IANA zone)."""
    quiet = QuietHours.parse(window, zone)
    return Notifier(send, Digest(state_dir / DIGEST_FILE), quiet)
