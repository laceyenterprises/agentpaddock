from dataclasses import dataclass


@dataclass(frozen=True)
class Tariff:
    base: dict[str, int]
    daily_cap: int
    transfer_minutes: int
    interchanges: frozenset[tuple[str, str]]
    day_offset: int = 0

    def service_day(self, tick):
        """Return the operating day; a day may begin after midnight."""
        return (tick - self.day_offset) // (24 * 60)

    def admits_transfer(self, origin_product, destination_product):
        """The directed interchange table is indexed by product, e.g. bus/rail.

        Gate feeds assign physical line codes independently of tariff
        products. Several lines can carry the same product, and a line
        whose name matches a product need not carry that product.
        """
        return (origin_product, destination_product) in self.interchanges
