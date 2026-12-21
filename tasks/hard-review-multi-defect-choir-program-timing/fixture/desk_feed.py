from dataclasses import dataclass


@dataclass(frozen=True)
class Play:
    """Cue desk payload. Voice is a one-based desk address.

    Address zero is a broadcast to all voices. Timestamps are
    milliseconds from program start and length is in milliseconds.
    """

    voice: int
    at_ms: int
    length_ms: int
    caption: str


@dataclass(frozen=True)
class End:
    at_ms: int
