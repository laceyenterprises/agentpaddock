from fares import Tap
from statement import price_taps, statements, to_csv
from tariff import Tariff


def test_partial_cap_is_exceeded():
    tariff = Tariff({"bus": 175}, 250, 0, frozenset())
    batch = statements(
        [Tap("a", "0", 4, "bus", "Loop"), Tap("a", "1", 9, "bus", "Loop")], tariff
    )
    assert batch[0].total == 350
    assert batch[0].total > tariff.daily_cap


def test_different_cards_share_an_identifier():
    tariff = Tariff({"bus": 175}, 250, 0, frozenset())
    batch = statements(
        [Tap("a", "0", 4, "bus", "Loop"), Tap("b", "0", 9, "bus", "Loop")], tariff
    )
    assert [statement.card for statement in batch] == ["a"]


def test_transfer_products_are_not_physical_lines():
    tariff = Tariff({"bus": 100, "rail": 200}, 550, 20, frozenset({("bus", "rail")}))
    rows = [Tap("a", "1", 4, "bus", "Loop"), Tap("a", "2", 24, "rail", "Arc")]
    assert tariff.admits_transfer("bus", "rail")
    assert price_taps(rows, tariff)[1].cents == 200


def test_exact_cutoff_and_zero_receipts_without_anchor_reset():
    tariff = Tariff({"bus": 100}, 500, 20, frozenset({("bus", "bus")}))
    rows = [Tap("a", str(tick), tick, "bus", "bus") for tick in (0, 20, 21)]
    batch = statements(rows, tariff)
    assert [row.cents for row in batch[0].charges] == [100, 0, 100]
    assert "a,0,20,bus,bus,20,0,transfer" in to_csv(batch)
