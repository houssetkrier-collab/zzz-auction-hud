"""CLI entry point supporting HUD launch, demo, offline image eval, backtest, and catalog validation."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import List, Optional

from .calibrator import calibrate_tier_priors
from .catalog import ItemCatalog
from .engine import ValuationEngine
from .models import Venue
from .replay import MatchReplayStore
from .vision.board_parser import BoardParser
from .vision.capture import RoiConfig, imread_unicode
from .vision.ocr_clues import (
    ClueOcrReader,
    parse_clue_lines,
    parse_single_price,
    validate_constraints_consistency,
)


def run_offline_eval(
    image_path: Path,
    venue_str: str,
    bid_str: str,
    clue_cost_str: str,
    clue_lines: List[str],
    catalog_path: Optional[Path] = None,
    use_full_roi: bool = False,
) -> int:
    catalog = ItemCatalog.load_default(catalog_path=catalog_path)
    roi = RoiConfig.load()
    parser = BoardParser(roi)
    engine = ValuationEngine(catalog)

    img = imread_unicode(image_path)
    if use_full_roi:
        h, w = img.shape[:2]
        rx, ry, rw, rh = roi.get_region("board")
        board_img = img[int(ry * h) : int((ry + rh) * h), int(rx * w) : int((rx + rw) * w)]
    else:
        board_img = img

    parsed = parser.parse_image(board_img)
    ocr = ClueOcrReader()
    all_lines = list(clue_lines)
    if use_full_roi and ocr.available:
        h, w = img.shape[:2]
        for key in ("reference_range", "clues"):
            rx, ry, rw, rh = roi.get_region(key)
            crop = img[int(ry * h) : int((ry + rh) * h), int(rx * w) : int((rx + rw) * w)]
            all_lines.extend(ocr.read_lines(crop))

    constraints = parse_clue_lines(all_lines)
    warns = validate_constraints_consistency(constraints, detected_blocks=len(parsed.blocks))
    bid = parse_single_price(bid_str) or 0.0
    clue_cost = parse_single_price(clue_cost_str) or 0.0
    res = engine.evaluate(
        blocks=parsed.blocks,
        venue=Venue(venue_str),
        constraints=constraints,
        current_bid=bid,
        clue_cost=clue_cost,
    )

    output = {
        "venue": res.venue.value,
        "catalog_items": len(catalog.items),
        "detected_blocks": res.block_count,
        "accepted_samples": res.accepted_samples,
        "used_fallback": res.used_fallback,
        "optimal_bid_cap_b_star": round(res.optimal_bid_cap, 1),
        "quantiles": {
            "p10": round(res.p10, 1),
            "p25_safe": round(res.p25, 1),
            "p50_median": round(res.p50, 1),
            "p62_5_aggressive": round(res.p62_5, 1),
            "p90": round(res.p90, 1),
            "mean": round(res.mean, 1),
        },
        "jackpot_4m_prob": round(res.jackpot_4m_prob, 4),
        "assassin_z_prob": round(res.assassin_z_prob, 4),
        "profit_prob": round(res.profit_prob, 4),
        "expected_net_profit": round(res.expected_net_profit, 1),
        "cvar_10_net": round(res.cvar_10_net, 1),
        "estimated_pass_rebate": round(res.estimated_pass_rebate, 1),
        "bid_button_plan": res.bid_button_plan,
        "recommendation_level": res.recommendation_level,
        "recommendation": res.recommendation,
        "risk_flags": [rf.reason for rf in res.risk_flags],
        "consistency_warnings": warns,
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="zzz-auction-hud",
        description="ZZZ Auction Tycoon v0.2 external valuation HUD, 1.25x game-theory solver & income ledger.",
    )
    ap.add_argument("--demo", action="store_true", help="Launch HUD with a 341-catalog Tycoon demo board")
    ap.add_argument("--eval-image", type=Path, default=None, help="Run headless valuation on a board screenshot")
    ap.add_argument("--full-screenshot", action="store_true", help="Crop board via ROI config instead of treating image as board crop")
    ap.add_argument("--venue", choices=["public", "nouveau", "tycoon"], default="tycoon")
    ap.add_argument("--bid", default="0", help="Current highest bid (e.g. 2400000 or 240万)")
    ap.add_argument("--clue-cost", default="0", help="Clue cost spent so far")
    ap.add_argument("--clue", action="append", default=[], help="Clue text (repeatable, e.g. --clue 'Z=2' --clue '单格均价10万')")
    ap.add_argument("--catalog", type=Path, default=None, help="Custom JSON catalog path")
    ap.add_argument("--validate-catalog", type=Path, default=None, help="Validate an external JSON/CSV catalog file")
    ap.add_argument("--backtest", action="store_true", help="Run N-round strategy backtest on the 341-item catalog")
    ap.add_argument("--rounds", type=int, default=100, help="Number of rounds for --backtest")
    ap.add_argument("--calibrate-priors", action="store_true", help="Run area-weighted Bootstrap prior calibration from replay logs")
    args = ap.parse_args(argv)

    if args.calibrate_priors:
        root_dir = Path(__file__).resolve().parents[2]
        cat = ItemCatalog.load_default(catalog_path=args.catalog)
        replays = MatchReplayStore(root_dir / "user_data" / "replays")
        samples = replays.collect_tile_counts_for_venue(Venue(args.venue))
        report = calibrate_tier_priors(cat, Venue(args.venue), samples)
        print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
        return 0

    if args.validate_catalog is not None:
        cat = ItemCatalog.load_default()
        count = cat.import_external(args.validate_catalog, replace=True)
        breakdown = {}
        for it in cat.items:
            breakdown[it.rarity.value] = breakdown.get(it.rarity.value, 0) + 1
        print(
            json.dumps(
                {
                    "valid": True,
                    "file": str(args.validate_catalog),
                    "total_items": count,
                    "by_rarity": breakdown,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.backtest:
        cat = ItemCatalog.load_default(catalog_path=args.catalog)
        engine = ValuationEngine(cat, seed=2026)
        report = engine.run_strategy_backtest(venue=Venue(args.venue), rounds=max(10, args.rounds))
        print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
        return 0

    if args.eval_image is not None:
        return run_offline_eval(
            image_path=args.eval_image,
            venue_str=args.venue,
            bid_str=args.bid,
            clue_cost_str=args.clue_cost,
            clue_lines=args.clue,
            catalog_path=args.catalog,
            use_full_roi=args.full_screenshot,
        )

    from .ui.hud_app import ZzzAuctionHudApp

    app = ZzzAuctionHudApp(demo_mode=args.demo)
    app.run()
    return 0
