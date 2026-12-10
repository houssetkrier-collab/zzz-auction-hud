"""OpenCV 12x10 board parser: HSV rarity classification & border-aware block grouping."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

import cv2
import numpy as np

from ..models import BoardBlock, Rarity
from .capture import RoiConfig


@dataclass
class BoardParseResult:
    grid: List[List[Rarity]]  # rows x cols
    blocks: List[BoardBlock]
    cell_confidences: List[List[float]]


class BoardParser:
    """Parses a cropped 12x10 Auction Tycoon board image into blocks."""

    def __init__(self, roi: RoiConfig) -> None:
        self.roi = roi
        self._last_frame_sig: bytes | None = None
        self._last_result: BoardParseResult | None = None

    @staticmethod
    def _frame_signature(board_bgr: np.ndarray) -> bytes:
        """Fast 32x24 quantized thumbnail hash to skip redundant parsing on static frames."""
        small = cv2.resize(board_bgr, (32, 24), interpolation=cv2.INTER_AREA)
        return (small // 16).tobytes()

    def parse_image(self, board_bgr: np.ndarray, use_cache: bool = True) -> BoardParseResult:
        if use_cache and board_bgr is not None and board_bgr.size > 0:
            sig = self._frame_signature(board_bgr)
            if sig == self._last_frame_sig and self._last_result is not None:
                return self._last_result
        rows = self.roi.board_rows
        cols = self.roi.board_cols
        h_img, w_img = board_bgr.shape[:2]
        if h_img < rows * 4 or w_img < cols * 4:
            empty_grid = [[Rarity.EMPTY for _ in range(cols)] for _ in range(rows)]
            empty_conf = [[0.0 for _ in range(cols)] for _ in range(rows)]
            return BoardParseResult(grid=empty_grid, blocks=[], cell_confidences=empty_conf)

        hsv_img = cv2.cvtColor(board_bgr, cv2.COLOR_BGR2HSV)
        cell_h = h_img / rows
        cell_w = w_img / cols
        margin = float(self.roi.data.get("cell_sample_margin", 0.26))
        thresholds = self.roi.data.get("hsv_thresholds", {})

        grid: List[List[Rarity]] = [[Rarity.EMPTY for _ in range(cols)] for _ in range(rows)]
        conf: List[List[float]] = [[0.0 for _ in range(cols)] for _ in range(rows)]
        cell_lab_means = np.zeros((rows, cols, 3), dtype=np.float32)
        lab_img = cv2.cvtColor(board_bgr, cv2.COLOR_BGR2LAB)

        for r in range(rows):
            y0 = int(round(r * cell_h))
            y1 = int(round((r + 1) * cell_h))
            pad_y = max(1, int(round((y1 - y0) * margin)))
            sy0, sy1 = min(y1 - 1, y0 + pad_y), max(y0 + 1, y1 - pad_y)
            for c in range(cols):
                x0 = int(round(c * cell_w))
                x1 = int(round((c + 1) * cell_w))
                pad_x = max(1, int(round((x1 - x0) * margin)))
                sx0, sx1 = min(x1 - 1, x0 + pad_x), max(x0 + 1, x1 - pad_x)

                patch_hsv = hsv_img[sy0:sy1:2, sx0:sx1:2]
                patch_lab = lab_img[sy0:sy1:2, sx0:sx1:2]
                if patch_hsv.size == 0:
                    patch_hsv = hsv_img[sy0:sy1, sx0:sx1]
                    patch_lab = lab_img[sy0:sy1, sx0:sx1]
                cell_lab_means[r, c] = np.mean(patch_lab.reshape(-1, 3), axis=0)
                rarity, score = self._classify_patch(patch_hsv, thresholds)
                grid[r][c] = rarity
                conf[r][c] = score

        blocks = self._group_blocks(grid, lab_img, cell_lab_means, cell_w, cell_h)
        res = BoardParseResult(grid=grid, blocks=blocks, cell_confidences=conf)
        if use_cache and board_bgr is not None and board_bgr.size > 0:
            self._last_frame_sig = self._frame_signature(board_bgr)
            self._last_result = res
        return res

    @staticmethod
    def _classify_patch(patch_hsv: np.ndarray, thresholds: Dict) -> Tuple[Rarity, float]:
        flat = patch_hsv.reshape(-1, 3)
        med_h = float(np.median(flat[:, 0]))
        med_s = float(np.median(flat[:, 1]))
        med_v = float(np.median(flat[:, 2]))

        # Check saturated rarity colors first
        for r_key in ("Z", "S", "A", "B", "C"):
            cfg = thresholds.get(r_key)
            if not cfg:
                continue
            s_lo, s_hi = cfg["s"]
            v_lo, v_hi = cfg["v"]
            if not (s_lo <= med_s <= s_hi and v_lo <= med_v <= v_hi):
                continue
            h_lo, h_hi = cfg["h"]
            in_h = h_lo <= med_h <= h_hi
            if "h2" in cfg:
                h2_lo, h2_hi = cfg["h2"]
                in_h = in_h or (h2_lo <= med_h <= h2_hi)
            if in_h:
                score = min(1.0, (med_s / 255.0) * 0.6 + (med_v / 255.0) * 0.4)
                return Rarity(r_key), round(score, 3)

        # Unrevealed white/light-gray outline cell
        unk_cfg = thresholds.get("UNKNOWN", {"s_max": 48, "v_min": 150})
        if med_s <= float(unk_cfg["s_max"]) and med_v >= float(unk_cfg["v_min"]):
            return Rarity.UNKNOWN, round(min(1.0, med_v / 255.0), 3)

        return Rarity.EMPTY, 0.9

    def _group_blocks(
        self,
        grid: List[List[Rarity]],
        lab_img: np.ndarray,
        cell_lab_means: np.ndarray,
        cell_w: float,
        cell_h: float,
    ) -> List[BoardBlock]:
        rows = len(grid)
        cols = len(grid[0])
        h_img, w_img = lab_img.shape[:2]
        border_thresh = float(self.roi.data.get("border_diff_threshold", 28.0))

        def _is_connected(r1: int, c1: int, r2: int, c2: int) -> bool:
            if grid[r1][c1] != grid[r2][c2]:
                return False
            avg_lab = 0.5 * (cell_lab_means[r1, c1] + cell_lab_means[r2, c2])
            if r1 == r2:
                # Vertical boundary between (r1, min(c1,c2)) and (r1, max(c1,c2))
                bx = int(round(max(c1, c2) * cell_w))
                y0 = int(round((r1 + 0.28) * cell_h))
                y1 = int(round((r1 + 0.72) * cell_h))
                strip = lab_img[max(0, y0) : min(h_img, y1), max(0, bx - 2) : min(w_img, bx + 2)]
            else:
                # Horizontal boundary between (min(r1,r2), c1) and (max(r1,r2), c1)
                by = int(round(max(r1, r2) * cell_h))
                x0 = int(round((c1 + 0.28) * cell_w))
                x1 = int(round((c1 + 0.72) * cell_w))
                strip = lab_img[max(0, by - 2) : min(h_img, by + 2), max(0, x0) : min(w_img, x1)]

            if strip.size == 0:
                return True
            # Compare boundary strip median LAB against interior cells; dark/bright seam splits distinct items
            strip_med = np.median(strip.reshape(-1, 3), axis=0)
            diff = float(np.linalg.norm(strip_med - avg_lab))
            return diff < border_thresh

        visited = [[False for _ in range(cols)] for _ in range(rows)]
        blocks: List[BoardBlock] = []
        next_id = 1

        for r in range(rows):
            for c in range(cols):
                if visited[r][c] or grid[r][c] == Rarity.EMPTY:
                    continue
                q: deque[Tuple[int, int]] = deque([(r, c)])
                visited[r][c] = True
                cells: List[Tuple[int, int]] = []
                while q:
                    cr, cc = q.popleft()
                    cells.append((cr, cc))
                    for dr, dc in ((0, 1), (1, 0), (0, -1), (-1, 0)):
                        nr, nc = cr + dr, cc + dc
                        if 0 <= nr < rows and 0 <= nc < cols and not visited[nr][nc]:
                            if _is_connected(cr, cc, nr, nc):
                                visited[nr][nc] = True
                                q.append((nr, nc))

                min_r = min(x[0] for x in cells)
                max_r = max(x[0] for x in cells)
                min_c = min(x[1] for x in cells)
                max_c = max(x[1] for x in cells)
                blocks.append(
                    BoardBlock(
                        block_id=next_id,
                        row=min_r,
                        col=min_c,
                        width=max_c - min_c + 1,
                        height=max_r - min_r + 1,
                        rarity=grid[r][c],
                        cells=cells,
                    )
                )
                next_id += 1
        return blocks

    @staticmethod
    def blocks_from_grid(grid: Sequence[Sequence[Rarity]]) -> List[BoardBlock]:
        """Group a manually edited rarity grid into rectangular BoardBlocks via connected components."""
        rows = len(grid)
        cols = len(grid[0]) if rows else 0
        visited = [[False for _ in range(cols)] for _ in range(rows)]
        blocks: List[BoardBlock] = []
        next_id = 1

        for r in range(rows):
            for c in range(cols):
                if visited[r][c] or grid[r][c] == Rarity.EMPTY:
                    continue
                rarity = grid[r][c]
                q: deque[Tuple[int, int]] = deque([(r, c)])
                visited[r][c] = True
                cells: List[Tuple[int, int]] = []
                while q:
                    cr, cc = q.popleft()
                    cells.append((cr, cc))
                    for dr, dc in ((0, 1), (1, 0), (0, -1), (-1, 0)):
                        nr, nc = cr + dr, cc + dc
                        if (
                            0 <= nr < rows
                            and 0 <= nc < cols
                            and not visited[nr][nc]
                            and grid[nr][nc] == rarity
                        ):
                            visited[nr][nc] = True
                            q.append((nr, nc))
                min_r = min(x[0] for x in cells)
                max_r = max(x[0] for x in cells)
                min_c = min(x[1] for x in cells)
                max_c = max(x[1] for x in cells)
                blocks.append(
                    BoardBlock(
                        block_id=next_id,
                        row=min_r,
                        col=min_c,
                        width=max_c - min_c + 1,
                        height=max_r - min_r + 1,
                        rarity=rarity,
                        cells=cells,
                    )
                )
                next_id += 1
        return blocks


SYNTHETIC_BGR_MAP: Dict[Rarity, Tuple[int, int, int]] = {
    Rarity.EMPTY: (28, 22, 18),
    Rarity.UNKNOWN: (218, 212, 206),
    Rarity.C: (95, 215, 70),
    Rarity.B: (235, 165, 45),
    Rarity.A: (230, 95, 185),
    Rarity.S: (45, 205, 248),
    Rarity.Z: (75, 55, 240),
}


def draw_debug_overlay(
    board_bgr: np.ndarray,
    parsed: BoardParseResult,
    cols: int = 12,
    rows: int = 10,
) -> np.ndarray:
    """Draw 12x10 grid lines, detected block boxes, and rarity labels for troubleshooting."""
    vis = board_bgr.copy()
    h_img, w_img = vis.shape[:2]
    cw = w_img / max(1, cols)
    ch = h_img / max(1, rows)

    for c in range(1, cols):
        x = int(round(c * cw))
        cv2.line(vis, (x, 0), (x, h_img - 1), (90, 90, 90), 1)
    for r in range(1, rows):
        y = int(round(r * ch))
        cv2.line(vis, (0, y), (w_img - 1, y), (90, 90, 90), 1)

    for blk in parsed.blocks:
        x1 = int(round(blk.col * cw)) + 2
        y1 = int(round(blk.row * ch)) + 2
        x2 = int(round((blk.col + blk.width) * cw)) - 2
        y2 = int(round((blk.row + blk.height) * ch)) - 2
        color = SYNTHETIC_BGR_MAP.get(blk.rarity, (255, 255, 255))
        cv2.rectangle(vis, (x1, y1), (x2, y2), color, 2)
        tag = "?" if blk.rarity == Rarity.UNKNOWN else blk.rarity.value
        label = f"{tag}({blk.width}x{blk.height})"
        cv2.putText(
            vis,
            label,
            (x1 + 3, min(h_img - 4, y1 + 16)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.42,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
    return vis


def render_synthetic_board(
    blocks: Sequence[BoardBlock],
    cols: int = 12,
    rows: int = 10,
    cell_px: int = 48,
) -> np.ndarray:
    """Render a realistic synthetic 12x10 board BGR image for testing and demo mode."""
    img = np.zeros((rows * cell_px, cols * cell_px, 3), dtype=np.uint8)
    img[:, :] = SYNTHETIC_BGR_MAP[Rarity.EMPTY]

    # Subtle background grid lines
    for r in range(rows + 1):
        y = min(rows * cell_px - 1, r * cell_px)
        cv2.line(img, (0, y), (cols * cell_px - 1, y), (45, 38, 34), 1)
    for c in range(cols + 1):
        x = min(cols * cell_px - 1, c * cell_px)
        cv2.line(img, (x, 0), (x, rows * cell_px - 1), (45, 38, 34), 1)

    for blk in blocks:
        if blk.rarity == Rarity.EMPTY:
            continue
        x1 = blk.col * cell_px + 3
        y1 = blk.row * cell_px + 3
        x2 = (blk.col + blk.width) * cell_px - 3
        y2 = (blk.row + blk.height) * cell_px - 3
        fill = SYNTHETIC_BGR_MAP[blk.rarity]
        cv2.rectangle(img, (x1, y1), (x2, y2), fill, thickness=-1)
        # Distinct dark outer seam + bright inner bevel separating adjacent items
        cv2.rectangle(img, (x1 - 2, y1 - 2), (x2 + 2, y2 + 2), (14, 12, 12), thickness=3)
        bevel = tuple(min(255, int(ch * 1.15)) for ch in fill)
        cv2.rectangle(img, (x1 + 1, y1 + 1), (x2 - 1, y2 - 1), bevel, thickness=1)
    return img
