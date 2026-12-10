"""Tests for 341-item catalog invariants, 1.25x B* solver, god-tier clues, and backtester."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from zzz_auction.catalog import ItemCatalog
from zzz_auction.engine import ValuationEngine, format_bid_button_plan, solve_optimal_bid_cap
from zzz_auction.models import BoardBlock, ClueConstraints, Rarity, Venue


class TestValuationEngineV2(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.learned_path = Path(self.tmp.name) / "learned.json"
        self.catalog = ItemCatalog.load_default(learned_path=self.learned_path)
        self.engine = ValuationEngine(self.catalog, seed=42)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_341_catalog_loaded_and_structural_invariants(self) -> None:
        self.assertEqual(len(self.catalog.items), 341)
        # 3x4 / 4x3 in the 341 catalog only exist as Z or S
        r_3x4 = self.catalog.valid_rarities_for_shape(3, 4)
        self.assertTrue(r_3x4.issubset({Rarity.Z, Rarity.S}))
        # 3x3 has zero Z-rank items
        r_3x3 = self.catalog.valid_rarities_for_shape(3, 3)
        self.assertNotIn(Rarity.Z, r_3x3)

    def test_optimal_bid_cap_125x_refund_equation(self) -> None:
        samples = np.array([1_000_000.0, 2_000_000.0, 3_000_000.0, 4_000_000.0])
        b_star = solve_optimal_bid_cap(samples, rebate_rate=0.25)
        # With symmetric spread and 25% refund on overbid, B* must be strictly below mean (2.5M)
        self.assertGreater(b_star, 2_000_000.0)
        self.assertLess(b_star, 2_500_000.0)
        edge = float(np.mean(samples - b_star) - 0.25 * np.mean(np.maximum(0.0, b_star - samples)))
        self.assertAlmostEqual(edge, 0.0, delta=50.0)

        plan = format_bid_button_plan(1_000_000.0, 3_600_000.0, (500_000.0, 2_000_000.0))
        self.assertIn("1×+200万", plan)
        self.assertIn("1×+50万", plan)

    def test_quantiles_and_god_tier_per_tile_clue(self) -> None:
        blocks = [
            BoardBlock(1, 0, 0, 2, 2, Rarity.Z),
            BoardBlock(2, 0, 3, 3, 4, Rarity.UNKNOWN),
            BoardBlock(3, 3, 0, 2, 2, Rarity.S),
            BoardBlock(4, 3, 3, 2, 2, Rarity.UNKNOWN),
        ]
        constraints = ClueConstraints(
            exact_rarity_counts={Rarity.Z: 2},
            avg_price_per_tile_range=(80_000.0, 260_000.0),
        )
        res = self.engine.evaluate(
            blocks=blocks,
            venue=Venue.TYCOON,
            constraints=constraints,
            current_bid=2_200_000.0,
            clue_cost=100_000.0,
            num_samples=6000,
        )
        self.assertGreater(res.accepted_samples, 50)
        self.assertLessEqual(res.p10, res.p25)
        self.assertLessEqual(res.p25, res.p50)
        self.assertLessEqual(res.p50, res.p90)
        self.assertGreater(res.optimal_bid_cap, 0.0)
        self.assertEqual(len(res.block_expected_values), len(blocks))

    def test_buy_vs_pass_recommendation(self) -> None:
        blocks = [
            BoardBlock(1, 0, 0, 2, 2, Rarity.S, exact_price=800_000.0),
            BoardBlock(2, 0, 3, 2, 2, Rarity.Z, exact_price=2_000_000.0),
        ]
        res_low = self.engine.evaluate(blocks=blocks, current_bid=1_500_000.0, clue_cost=100_000.0)
        self.assertEqual(res_low.recommendation_level, "BUY")
        self.assertAlmostEqual(res_low.expected_net_profit, 1_200_000.0, delta=10.0)

        res_high = self.engine.evaluate(blocks=blocks, current_bid=3_500_000.0, clue_cost=100_000.0)
        self.assertEqual(res_high.recommendation_level, "PASS")
        self.assertAlmostEqual(res_high.estimated_pass_rebate, 175_000.0, delta=50.0)

    def test_bayesian_calibration_shifts_mean(self) -> None:
        blocks = [BoardBlock(1, 0, 0, 2, 2, Rarity.S)]
        before = self.engine.evaluate(blocks=blocks, venue=Venue.TYCOON, num_samples=4000).mean
        for _ in range(15):
            self.catalog.record_observation(Venue.TYCOON, Rarity.S, area=4, observed_price=950_000.0)
        after = self.engine.evaluate(blocks=blocks, venue=Venue.TYCOON, num_samples=4000).mean
        self.assertGreater(after, before + 150_000.0)
        self.assertTrue(self.learned_path.exists())

    def test_strategy_backtest_runs(self) -> None:
        report = self.engine.run_strategy_backtest(venue=Venue.TYCOON, rounds=25)
        self.assertEqual(report.rounds, 25)
        self.assertIn("1.25x博弈最优(B*)", report.strategies)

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
                        "category": "音像文件",
                        "price": 4000000,
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        cnt = self.catalog.import_external(custom_file, replace=True)
        self.assertEqual(cnt, 1)
        res = self.engine.evaluate([BoardBlock(1, 0, 0, 2, 2, Rarity.Z)], venue=Venue.TYCOON)
        self.assertAlmostEqual(res.p50, 4_000_000.0, delta=10.0)
        self.assertGreater(res.jackpot_4m_prob, 0.99)


if __name__ == "__main__":
    unittest.main()
