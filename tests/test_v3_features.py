"""Tests for v0.3.0: Bootstrap prior calibrator, replay store, frame cache, and autopilot safety gate."""

from __future__ import annotations

import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from zzz_auction.automation import AutopilotConfig, AutopilotController, AutopilotMode, AutopilotStage
from zzz_auction.calibrator import calibrate_tier_priors
from zzz_auction.catalog import ItemCatalog
from zzz_auction.engine import ValuationEngine
from zzz_auction.models import BoardBlock, ClueConstraints, Rarity, Venue
from zzz_auction.replay import MatchReplayStore
from zzz_auction.vision.board_parser import BoardParser, render_synthetic_board
from zzz_auction.vision.capture import RoiConfig, ScreenCapturer


class TestV3Features(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.catalog = ItemCatalog.load_default()
        self.engine = ValuationEngine(self.catalog, seed=123)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_bootstrap_prior_calibrator_and_replay_store(self) -> None:
        store = MatchReplayStore(Path(self.tmp.name) / "replays")
        grid = [[Rarity.EMPTY for _ in range(12)] for _ in range(10)]
        for r in range(2):
            for c in range(2):
                grid[r][c] = Rarity.Z
                grid[r + 3][c] = Rarity.S
                grid[r + 6][c] = Rarity.A

        fp = store.save_replay(
            venue=Venue.TYCOON,
            character="卡芙卡",
            grid=grid,
            blocks=[BoardBlock(1, 0, 0, 2, 2, Rarity.Z)],
            constraints=ClueConstraints(raw_texts=["Z=1"]),
            result=None,
            actual_value=2_000_000.0,
            outcome="WON",
        )
        self.assertTrue(fp.exists())
        samples = store.collect_tile_counts_for_venue(Venue.TYCOON)
        self.assertEqual(len(samples), 1)

        # Synthesize 25 matches and verify Bootstrap CI ordering
        synthetic = [
            {Rarity.C: 6, Rarity.B: 10, Rarity.A: 22, Rarity.S: 26, Rarity.Z: 12}
            for _ in range(25)
        ]
        report = calibrate_tier_priors(self.catalog, Venue.TYCOON, synthetic, n_bootstrap=400)
        self.assertEqual(report.match_count, 25)
        self.assertEqual(len(report.rows), 5)
        for row in report.rows:
            self.assertLessEqual(row.ci90_low, row.calibrated_item_share + 1e-6)
            self.assertLessEqual(row.calibrated_item_share, row.ci90_high + 1e-6)

    def test_board_parser_static_frame_cache(self) -> None:
        roi = RoiConfig.load()
        parser = BoardParser(roi)
        img = render_synthetic_board([BoardBlock(1, 0, 0, 2, 2, Rarity.S)])
        r1 = parser.parse_image(img, use_cache=True)
        r2 = parser.parse_image(img, use_cache=True)
        self.assertIs(r1, r2)

    def test_autopilot_risk_gate_and_dry_run(self) -> None:
        roi = RoiConfig.load()
        cap = ScreenCapturer(roi)
        res = self.engine.evaluate(
            blocks=[BoardBlock(1, 0, 0, 2, 2, Rarity.Z, exact_price=3_000_000.0)],
            venue=Venue.TYCOON,
            current_bid=1_000_000.0,
        )
        cfg = AutopilotConfig.load()
        cfg.loop_interval_sec = 0.08
        bot = AutopilotController(
            capturer=cap,
            evaluate_fn=lambda: res,
            venue_fn=lambda: Venue.TYCOON,
            config=cfg,
        )

        # Safety gate MUST reject LIVE_AUTO without explicit risk_acknowledged=True
        with self.assertRaises(PermissionError):
            bot.start(AutopilotMode.LIVE_AUTO, risk_acknowledged=False)

        # Bid decision check
        act, _ = bot.decide_bid_action(res)
        self.assertIn(act, ("bid_small", "bid_big"))

        # Dry-Run executes safely without sending real mouse clicks
        bot.start(AutopilotMode.DRY_RUN, risk_acknowledged=False)
        time.sleep(0.22)
        bot.emergency_stop("unit test stop")
        self.assertFalse(bot.status.running)
        self.assertEqual(bot.status.stage, AutopilotStage.EMERGENCY_STOPPED.value)
        self.assertTrue(any("Dry-Run" in line for line in bot.status.logs))


if __name__ == "__main__":
    unittest.main()
