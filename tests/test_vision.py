"""End-to-end tests for 12x10 OpenCV board parsing and Chinese clue parsing."""

from __future__ import annotations

import unittest

from zzz_auction.models import BoardBlock, Rarity
from zzz_auction.vision.board_parser import BoardParser, draw_debug_overlay, render_synthetic_board
from zzz_auction.vision.capture import RoiConfig
from zzz_auction.vision.ocr_clues import parse_clue_lines, parse_price_range, parse_single_price


class TestVisionAndClues(unittest.TestCase):
    def test_synthetic_board_roundtrip_and_adjacent_same_rarity_split(self) -> None:
        roi = RoiConfig.load()
        parser = BoardParser(roi)

        # Place two adjacent S-rank 2x2 items touching horizontally to verify seam splitting!
        expected = [
            BoardBlock(1, 0, 0, 2, 2, Rarity.Z),
            BoardBlock(2, 0, 3, 2, 2, Rarity.S),
            BoardBlock(3, 0, 5, 2, 2, Rarity.S),  # Adjacent to block 2!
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

    def test_clue_and_price_parsing(self) -> None:
        self.assertEqual(parse_single_price("当前最高出价：21.5万"), 215000.0)
        self.assertEqual(parse_single_price("330,000"), 330000.0)
        self.assertEqual(parse_price_range("参考估值 14.0万 ~ 43.7万"), (140000.0, 437000.0))

        c = parse_clue_lines(
            [
                "参考估值 18万-46万",
                "盘面中共有2件Z级藏品",
                "至少包含3件S级藏品",
                "无C级藏品",
                "至多1件B级",
                "藏品总数:11件",
            ]
        )
        self.assertEqual(c.ref_min, 180000.0)
        self.assertEqual(c.ref_max, 460000.0)
        self.assertEqual(c.exact_rarity_counts[Rarity.Z], 2)
        self.assertEqual(c.exact_rarity_counts[Rarity.C], 0)
        self.assertEqual(c.min_rarity_counts[Rarity.S], 3)
        self.assertEqual(c.max_rarity_counts[Rarity.B], 1)
        self.assertEqual(c.total_items_exact, 11)


if __name__ == "__main__":
    unittest.main()
