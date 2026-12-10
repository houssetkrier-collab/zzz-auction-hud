"""Tests for SQLite income ledger, aggregation, and CSV/JSON export."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from zzz_auction.ledger import IncomeLedger


class TestIncomeLedger(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "ledger.sqlite3"
        self.ledger = IncomeLedger(self.db_path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_add_summarize_delete_and_export(self) -> None:
        r1 = self.ledger.add_match(
            venue="tycoon",
            outcome="WON",
            clue_cost=15000,
            bid_price=280000,
            actual_value=360000,
            character="叶瞬光",
            predicted_p50=345000,
        )
        r2 = self.ledger.add_match(
            venue="tycoon",
            outcome="PASS_REBATE",
            clue_cost=10000,
            rebate_received=28000,
            character="卡芙卡",
        )
        r3 = self.ledger.add_match(
            venue="nouveau",
            outcome="PASS_ZERO",
            clue_cost=8000,
            character="叶瞬光",
        )

        self.assertAlmostEqual(r1.net_profit, 65000.0)
        self.assertAlmostEqual(r2.net_profit, 18000.0)
        self.assertAlmostEqual(r3.net_profit, -8000.0)

        summary = self.ledger.summarize()
        self.assertEqual(summary.total_matches, 3)
        self.assertEqual(summary.won_matches, 1)
        self.assertEqual(summary.pass_rebate_matches, 1)
        self.assertAlmostEqual(summary.total_net_profit, 75000.0)
        self.assertAlmostEqual(summary.profitable_rate, 2 / 3)
        self.assertIn("tycoon", summary.by_venue)
        self.assertIn("叶瞬光", summary.by_character)

        csv_out = Path(self.tmp.name) / "out.csv"
        json_out = Path(self.tmp.name) / "out.json"
        self.assertEqual(self.ledger.export_csv(csv_out), 3)
        self.assertEqual(self.ledger.export_json(json_out), 3)
        self.assertTrue(csv_out.exists())
        parsed = json.loads(json_out.read_text(encoding="utf-8"))
        self.assertEqual(len(parsed["matches"]), 3)

        self.assertTrue(self.ledger.delete_match(r3.id))
        self.assertEqual(self.ledger.summarize().total_matches, 2)


if __name__ == "__main__":
    unittest.main()
