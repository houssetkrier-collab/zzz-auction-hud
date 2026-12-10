"""Tests for valuation engine, constraints, risk flags, and Bayesian prior calibration."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from zzz_auction.catalog import ItemCatalog
from zzz_auction.engine import ValuationEngine
from zzz_auction.models import BoardBlock, ClueConstraints, Rarity, Venue


class TestValuationEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.learned_path = Path(self.tmp.name) / "learned.json"
        self.catalog = ItemCatalog.load_default(learned_path=self.learned_path)
        self.engine = ValuationEngine(self.catalog, seed=42)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_quantiles_monotonic_and_constraint_respected(self) -> None:
        blocks = [
            BoardBlock(1, 0, 0, 2, 2, Rarity.Z),
            BoardBlock(2, 0, 3, 2, 2, Rarity.S),
            BoardBlock(3, 3, 0, 2, 2, Rarity.UNKNOWN),
            BoardBlock(4, 3, 3, 2, 2, Rarity.UNKNOWN),
            BoardBlock(5, 6, 0, 1, 2, Rarity.A),
        ]
        constraints = ClueConstraints(
            ref_min=200000.0,
            ref_max=420000.0,
            exact_rarity_counts={Rarity.Z: 2},
        )
        res = self.engine.evaluate(
            blocks=blocks,
            venue=Venue.TYCOON,
            constraints=constraints,
            current_bid=240000.0,
            clue_cost=12000.0,
            num_samples=6000,
        )
        self.assertFalse(res.used_fallback)
        self.assertGreater(res.accepted_samples, 100)
        self.assertGreaterEqual(res.min_val, 200000.0)
        self.assertLessEqual(res.max_val, 420000.0)
        self.assertLessEqual(res.p10, res.p25)
        self.assertLessEqual(res.p25, res.p50)
        self.assertLessEqual(res.p50, res.p62_5)
        self.assertLessEqual(res.p62_5, res.p90)
        self.assertGreaterEqual(res.profit_prob, 0.0)
        self.assertLessEqual(res.profit_prob, 1.0)
        self.assertTrue(any(rf.rarity == Rarity.Z for rf in res.risk_flags))

    def test_buy_vs_pass_recommendation(self) -> None:
        blocks = [
            BoardBlock(1, 0, 0, 2, 2, Rarity.S, exact_price=80000.0),
            BoardBlock(2, 0, 3, 2, 2, Rarity.Z, exact_price=160000.0),
        ]
        res_low = self.engine.evaluate(blocks=blocks, current_bid=150000.0, clue_cost=10000.0)
        self.assertEqual(res_low.recommendation_level, "BUY")
        self.assertAlmostEqual(res_low.expected_net_profit, 80000.0, delta=1.0)

        res_high = self.engine.evaluate(blocks=blocks, current_bid=310000.0, clue_cost=10000.0)
        self.assertEqual(res_high.recommendation_level, "PASS")
        self.assertGreater(res_high.estimated_pass_rebate, 0.0)

    def test_bayesian_calibration_shifts_mean(self) -> None:
        blocks = [BoardBlock(1, 0, 0, 2, 2, Rarity.S)]
        before = self.engine.evaluate(blocks=blocks, venue=Venue.TYCOON, num_samples=4000).mean
        for _ in range(12):
            self.catalog.record_observation(Venue.TYCOON, Rarity.S, area=4, observed_price=120000.0)
        after = self.engine.evaluate(blocks=blocks, venue=Venue.TYCOON, num_samples=4000).mean
        self.assertGreater(after, before + 15000.0)
        self.assertTrue(self.learned_path.exists())

    def test_external_json_catalog_import(self) -> None:
        custom_file = Path(self.tmp.name) / "custom.json"
        custom_file.write_text(
            json.dumps(
                [
                    {
                        "id": "x1",
                        "name": "测试Z级孤品",
                        "rarity": "Z",
                        "width": 2,
                        "height": 2,
                        "category": "秘宝",
                        "price": 500000,
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        cnt = self.catalog.import_external(custom_file, replace=True)
        self.assertEqual(cnt, 1)
        res = self.engine.evaluate([BoardBlock(1, 0, 0, 2, 2, Rarity.Z)], venue=Venue.TYCOON)
        self.assertAlmostEqual(res.p50, 500000.0, delta=10.0)


if __name__ == "__main__":
    unittest.main()
