"""Ledger records kept by each participating collection."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Cast:
    """A replica record. A number is unique within its collection only."""

    collection: str
    number: str
    mass_g: int
    size: tuple[int, int, int]


@dataclass(frozen=True)
class DispatchRequest:
    collection: str
    number: str
    note: str = ""
