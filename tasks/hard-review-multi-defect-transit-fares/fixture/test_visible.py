import csv
import unittest
from io import StringIO

from fares import Tap
from statement import price_taps, select, statements, to_csv, totals_by_day
from tariff import Tariff


class StatementSmoke(unittest.TestCase):
    def setUp(self):
        self.tariff = Tariff(
            {"bus": 150, "rail": 250},
            500,
            30,
            frozenset({("bus", "rail")}),
            day_offset=180,
        )

    def test_basic_interchange(self):
        taps = [
            Tap("oak", "first", 200, "bus", "bus"),
            Tap("oak", "second", 215, "rail", "rail"),
        ]
        batch = statements(taps, self.tariff)
        self.assertEqual(batch[0].total, 150)
        self.assertEqual(batch[0].by_reason(), {"base": 1, "transfer": 1})
        self.assertEqual(totals_by_day(batch), {0: 150})
        receipts = list(csv.DictReader(StringIO(to_csv(batch))))
        self.assertEqual(
            [receipt["reason"] for receipt in receipts], ["base", "transfer"]
        )

    def test_service_day_cutover(self):
        taps = [
            Tap("oak", "first", 179, "bus", "bus"),
            Tap("oak", "second", 180, "rail", "rail"),
        ]
        batch = statements(taps, self.tariff)
        self.assertEqual([row.total for row in batch], [150, 250])
        self.assertEqual(select(batch, first_day=0, stop_day=1), [batch[1]])
        self.assertEqual(select(batch, first_day=0, stop_day=1, card="ash"), [])

    def test_duplicate_keeps_first_feed_entry(self):
        taps = [
            Tap("oak", "first", 200, "rail", "rail"),
            Tap("oak", "first", 199, "bus", "bus"),
        ]
        self.assertEqual(
            [row.cents for row in price_taps(iter(taps), self.tariff)], [250]
        )

    def test_separate_cards_and_itemized_totals(self):
        from statement import card_totals, product_summary

        batch = statements(
            [
                Tap("elm", "elm1", 210, "rail", "rail"),
                Tap("oak", "oak1", 211, "bus", "bus"),
                Tap("oak", "oak2", 218, "rail", "rail"),
            ],
            self.tariff,
        )
        self.assertEqual([entry.card for entry in batch], ["elm", "oak"])
        self.assertEqual(card_totals(batch, "oak"), {0: 150})
        self.assertEqual(card_totals(batch, "absent"), {})
        self.assertEqual(
            product_summary(batch),
            {
                "bus": {"taps": 1, "cents": 150},
                "rail": {"taps": 2, "cents": 250},
            },
        )

    def test_chronology_and_order_of_ties(self):
        rows = [
            Tap("elm", "three", 245, "rail", "rail"),
            Tap("elm", "one", 210, "rail", "rail"),
            Tap("elm", "two", 210, "bus", "bus"),
        ]
        (statement,) = statements(rows, self.tariff)
        self.assertEqual(
            [charge.tap.identifier for charge in statement.charges],
            ["one", "two", "three"],
        )

    def test_capped_receipts_are_reconciled(self):
        tariff = Tariff({"bus": 100}, 100, 0, frozenset())
        batch = statements(
            [
                Tap("elm", "first", 10, "bus", "bus"),
                Tap("elm", "second", 12, "bus", "bus"),
            ],
            tariff,
        )
        self.assertEqual(batch[0].total, 100)
        self.assertEqual(batch[0].by_reason(), {"base": 1, "cap": 1})

    def test_empty_batch(self):
        self.assertEqual(statements([], self.tariff), [])
        self.assertEqual(totals_by_day([]), {})
