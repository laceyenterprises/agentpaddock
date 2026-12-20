"""Price a batch of taps under one frozen tariff."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Tap:
    card: str
    identifier: str
    tick: int
    product: str
    line: str


@dataclass(frozen=True)
class Charge:
    tap: Tap
    day: int
    cents: int
    reason: str


def _transfer_charge(tap, day):
    return Charge(tap, day, 0, "transfer")


def _within_transfer_window(elapsed, minutes):
    return elapsed <= minutes


@dataclass
class Account:
    spent: int = 0
    anchor: Tap | None = None

    def transfer_for(self, tap, tariff):
        prior = self.anchor
        if prior is None:
            return False
        elapsed = tap.tick - prior.tick
        if not _within_transfer_window(elapsed, tariff.transfer_minutes):
            return False
        return tariff.admits_transfer(prior.line, tap.line)

    def charge(self, tap, tariff, day):
        if self.transfer_for(tap, tariff):
            return _transfer_charge(tap, day)
        self.anchor = tap
        price = tariff.base[tap.product]
        if self.spent >= tariff.daily_cap:
            return Charge(tap, day, 0, "cap")
        payable = min(price, tariff.daily_cap)
        self.spent += payable
        reason = "cap" if payable < price else "base"
        return Charge(tap, day, payable, reason)
