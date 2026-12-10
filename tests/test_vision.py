"""End-to-end tests for 12x10 OpenCV board parsing, OCR normalization, god-tier clues, and hotkeys."""

from __future__ import annotations

import unittest

from zzz_auction.hotkeys import parse_hotkey_spec
from zzz_auction.models import BoardBlock, Rarity
from zzz_auction.vision.board_parser import BoardParser, draw_debug_overlay, render_synthetic_board
from zzz_auction.vision.capture import RoiConfig
from zzz_auction.vision.ocr_clues import (
    normalize_ocr_text,
    parse_clue_lines,
    parse_price_range,
    parse_single_price,
    validate_constraints_consistency,
)


class TestVisionAndCluesV2(unittest.TestCase):
    def test_synthetic_board_roundtrip_and_adjacent_same_rarity_split(self) -> None:
        roi = RoiConfig.load()
        parser = BoardParser(roi)

        expected = [
            BoardBlock(1, 0, 0, 2, 2, Rarity.Z),
            BoardBlock(2, 0, 3, 2, 2, Rarity.S),
            BoardBlock(3, 0, 5, 2, 2, Rarity.S),  # Adjacent same-rarity split test
            BoardBlock(4, 3, 1, 3, 2, Rarity.UNKNOWN),
            BoardBlock(5, 6, 4, 2, 1, Rarity.A),
            BoardBlock(6, 7, 8, 1, 2, Rarity.B),
            BoardBlock(7, 8, 0, 2, 2, Rarity.C),
        ]
        img = render_synthetic_board(expected, cols=12, rows=10, cell_px=48)
        result = parser.parse_image(img)

        self.assertEqual(len(result.blocks), len(expected))
        got_sig = sorted((b.row, b.col, b.width, b.height, b.rarity) for b in result.blocks)
        exp_sig = sorted((b.row, b.col, b.width, b.height, b.rarity) for b in expected)
        self.assertEqual(got_sig, exp_sig)

        debug_img = draw_debug_overlay(img, result)
        self.assertEqual(debug_img.shape, img.shape)

    def test_ocr_normalization_god_tier_clues_and_consistency_gate(self) -> None:
        # Misread fixes: 方->万, O->0, 2级->Z级, 5级->S级
        self.assertEqual(normalize_ocr_text("参考估值 18O方 ~ 460方"), "参考估值 180万 ~ 460万")
        self.assertEqual(normalize_ocr_text("共有2件2级藏品"), "共有2件Z级藏品")
        self.assertEqual(normalize_ocr_text("至少包含3件5级"), "至少包含3件S级")

        self.assertEqual(parse_single_price("当前最高出价：215.0方"), 2_150_000.0)
        self.assertEqual(parse_price_range("参考估值 18O万 ~ 460万"), (1_800_000.0, 4_600_000.0))

        c = parse_clue_lines(
            [
                "参考估值 180万-460万",
                "单格均价 10万",
                "最高品质为S级",
                "不含工业物资",
                "S级总占格=12",
                "至少包含3件5级藏品",
                "无C级藏品",
                "至多1件B级",
                "藏品总数:11件",
            ]
        )
        self.assertEqual(c.ref_min, 1_800_000.0)
        self.assertEqual(c.ref_max, 4_600_000.0)
        self.assertIsNotNone(c.avg_price_per_tile_range)
        self.assertEqual(c.max_rarity_cap, Rarity.S)
        self.assertIn("工业物资", c.excluded_categories)
        self.assertEqual(c.rarity_tile_counts[Rarity.S], 12)
        self.assertEqual(c.min_rarity_counts[Rarity.S], 3)
        self.assertEqual(c.exact_rarity_counts[Rarity.C], 0)
        self.assertEqual(c.max_rarity_counts[Rarity.B], 1)

        # Consistency gate catches inverted/conflicting bounds
        bad = parse_clue_lines(["至少4件S级", "至多1件S级"])
        warns = validate_constraints_consistency(bad, detected_blocks=10)
        self.assertTrue(len(warns) >= 1)
        self.assertNotIn(Rarity.S, bad.min_rarity_counts)

    def test_custom_hotkey_parser(self) -> None:
        self.assertIsNotNone(parse_hotkey_spec("f8"))
        self.assertIsNotNone(parse_hotkey_spec("ctrl+alt+p"))
        self.assertIsNone(parse_hotkey_spec("invalid_key_xyz"))


if __name__ == "__main__":
    unittest.main()
