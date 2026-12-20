"""Prepare statements for import by the finance reconciliation job."""

import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
from io import StringIO

from fares import Account, Charge
from tariff import Tariff


@dataclass(frozen=True)
class Statement:
    card: str
    day: int
    charges: tuple[Charge, ...]

    @property
    def total(self):
        return sum(charge.cents for charge in self.charges)

    @property
    def lines(self):
        return tuple(
            dict(
                tap=charge.tap.identifier,
                line=charge.tap.line,
                product=charge.tap.product,
                tick=charge.tap.tick,
                cents=charge.cents,
                reason=charge.reason,
            )
            for charge in self.charges
        )

    def by_reason(self):
        """Count every receipt under its settlement reason."""
        return dict(Counter(charge.reason for charge in self.charges))


def price_taps(taps, tariff: Tariff):
    """Return one charge per distinct (card, identifier), sorted by tick.

    A cap applies independently to each card and service day.
    Transfer periods reset with each service day, even if adjacent
    taps are only a few minutes apart. A cap-discounted base tap
    still starts a transfer period.
    """
    accepted = []
    seen = set()
    for tap in taps:
        if tap.identifier in seen:
            continue
        seen.add(tap.identifier)
        accepted.append(tap)
    accounts = {}
    charges = []
    for tap in sorted(accepted, key=lambda item: item.tick):
        day = tariff.service_day(tap.tick)
        account = accounts.setdefault((tap.card, day), Account())
        charges.append(account.charge(tap, tariff, day))
    return charges


def statements(taps, tariff):
    grouped = defaultdict(list)
    for charge in price_taps(taps, tariff):
        grouped[charge.tap.card, charge.day].append(charge)
    return [
        Statement(card, day, tuple(grouped[card, day]))
        for card, day in sorted(grouped, key=lambda key: (key[1], key[0]))
    ]


def to_csv(batch):
    """Render one line per receipt, including zero-value lines."""
    output = StringIO()
    columns = ("card", "day", "tap", "line", "product", "tick", "cents", "reason")
    writer = csv.DictWriter(output, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for statement in batch:
        for row in statement.lines:
            writer.writerow(dict(row, card=statement.card, day=statement.day))
    return output.getvalue()


def totals_by_day(batch):
    totals = defaultdict(int)
    for statement in batch:
        totals[statement.day] += statement.total
    return dict(totals)


def product_summary(batch):
    """Report count and charged cents for each tariff product across a batch."""
    counts, cents = Counter(), Counter()
    for entry in batch:
        for charge in entry.charges:
            product = charge.tap.product
            counts[product] += 1
            cents[product] += charge.cents
    return {
        product: {"taps": counts[product], "cents": cents[product]}
        for product in sorted(counts)
    }


def card_totals(batch, card):
    """Build a day-to-cents summary for the selected card only."""
    return totals_by_day(entry for entry in batch if entry.card == card)


def select(batch, *, first_day, stop_day, card=None):
    """Filter statements without renumbering operating days."""
    return [
        entry
        for entry in batch
        if first_day <= entry.day < stop_day and (card is None or entry.card == card)
    ]
