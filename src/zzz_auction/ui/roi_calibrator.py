"""Interactive drag-box ROI calibrator with live 12x10 grid preview."""

from __future__ import annotations

import tkinter as tk
from typing import Callable, List, Optional, Tuple

from ..vision.capture import RoiConfig, WindowRect


CALIBRATION_STEPS: List[Tuple[str, str]] = [
    ("board", "步骤 1/4：拖拽框选【12×10 盲盒棋盘】外边界（框选时会显示 12×10 网格对齐线）"),
    ("reference_range", "步骤 2/4：拖拽框选【顶部官方参考估值区间】文字区（可按 Enter 跳过）"),
    ("current_bid", "步骤 3/4：拖拽框选【当前最高出价】数字区（可按 Enter 跳过）"),
    ("clues", "步骤 4/4：拖拽框选【线索文案】区域（可按 Enter 跳过）"),
]


class RoiCalibratorOverlay(tk.Toplevel):
    """Semi-transparent overlay covering the target window for drag-box ROI calibration."""

    def __init__(
        self,
        master: tk.Misc,
        target_rect: WindowRect,
        roi: RoiConfig,
        on_done: Optional[Callable[[bool], None]] = None,
    ) -> None:
        super().__init__(master)
        self.target_rect = target_rect
        self.roi = roi
        self.on_done = on_done
        self.step_idx = 0
        self._start_xy: Optional[Tuple[int, int]] = None
        self._saved_any = False

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.38)
        self.geometry(
            f"{target_rect.width}x{target_rect.height}+{target_rect.left}+{target_rect.top}"
        )
        self.configure(bg="#05070B")

        self.canvas = tk.Canvas(
            self,
            bg="#05070B",
            highlightthickness=2,
            highlightbackground="#F2D600",
            cursor="crosshair",
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.banner_bg = self.canvas.create_rectangle(
            20, 18, min(target_rect.width - 20, 960), 66, fill="#0D1015", outline="#F2D600", width=2
        )
        self.banner_text = self.canvas.create_text(
            36,
            42,
            anchor="w",
            fill="#F2D600",
            font=("Microsoft YaHei UI", 12, "bold"),
            text="",
        )
        self._draw_ids: List[int] = []

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", self._on_cancel)
        self.bind("<Return>", self._on_skip)
        self.focus_force()
        self._update_banner()

    def _update_banner(self) -> None:
        if self.step_idx >= len(CALIBRATION_STEPS):
            self._finish(True)
            return
        _, prompt = CALIBRATION_STEPS[self.step_idx]
        self.canvas.itemconfigure(
            self.banner_text, text=f"{prompt}    [Esc 退出 | Enter 跳过]"
        )

    def _clear_preview(self) -> None:
        for cid in self._draw_ids:
            self.canvas.delete(cid)
        self._draw_ids.clear()

    def _on_press(self, event: tk.Event) -> None:
        self._start_xy = (event.x, event.y)
        self._clear_preview()

    def _on_drag(self, event: tk.Event) -> None:
        if self._start_xy is None:
            return
        self._clear_preview()
        x0, y0 = self._start_xy
        x1, y1 = event.x, event.y
        lx, rx = min(x0, x1), max(x0, x1)
        ty, by = min(y0, y1), max(y0, y1)

        rect_id = self.canvas.create_rectangle(lx, ty, rx, by, outline="#00D4FF", width=2)
        self._draw_ids.append(rect_id)

        key, _ = CALIBRATION_STEPS[self.step_idx]
        if key == "board" and (rx - lx) > 40 and (by - ty) > 40:
            cols = self.roi.board_cols
            rows = self.roi.board_rows
            cw = (rx - lx) / cols
            ch = (by - ty) / rows
            for c in range(1, cols):
                gx = lx + c * cw
                self._draw_ids.append(
                    self.canvas.create_line(gx, ty, gx, by, fill="#4ADE80", width=1, dash=(3, 3))
                )
            for r in range(1, rows):
                gy = ty + r * ch
                self._draw_ids.append(
                    self.canvas.create_line(lx, gy, rx, gy, fill="#4ADE80", width=1, dash=(3, 3))
                )

    def _on_release(self, event: tk.Event) -> None:
        if self._start_xy is None:
            return
        x0, y0 = self._start_xy
        x1, y1 = event.x, event.y
        self._start_xy = None
        lx, rx = min(x0, x1), max(x0, x1)
        ty, by = min(y0, y1), max(y0, y1)
        if (rx - lx) < 12 or (by - ty) < 12:
            self._clear_preview()
            return

        w = max(1, self.target_rect.width)
        h = max(1, self.target_rect.height)
        rel_box = (lx / w, ty / h, (rx - lx) / w, (by - ty) / h)
        key, _ = CALIBRATION_STEPS[self.step_idx]
        self.roi.set_region(key, rel_box)
        self._saved_any = True
        self.step_idx += 1
        self._clear_preview()
        self._update_banner()

    def _on_skip(self, _event: tk.Event) -> None:
        self.step_idx += 1
        self._clear_preview()
        self._update_banner()

    def _on_cancel(self, _event: tk.Event) -> None:
        self._finish(self._saved_any)

    def _finish(self, saved: bool) -> None:
        if saved:
            self.roi.save()
        self.destroy()
        if self.on_done is not None:
            self.on_done(saved)
