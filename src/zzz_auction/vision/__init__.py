"""Screen capture, 12x10 board visual parsing, and clue OCR."""

from .board_parser import BoardParseResult, BoardParser, draw_debug_overlay, render_synthetic_board
from .capture import RoiConfig, ScreenCapturer, WindowRect
from .ocr_clues import ClueOcrReader, parse_clue_lines, parse_price_range, parse_single_price

__all__ = [
    "BoardParseResult",
    "BoardParser",
    "ClueOcrReader",
    "RoiConfig",
    "ScreenCapturer",
    "WindowRect",
    "draw_debug_overlay",
    "parse_clue_lines",
    "parse_price_range",
    "parse_single_price",
    "render_synthetic_board",
]
