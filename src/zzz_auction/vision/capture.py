"""Non-invasive Win32 window locator and screen region capture."""

from __future__ import annotations

import ctypes
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import ImageGrab

try:
    import mss  # type: ignore
except ImportError:
    mss = None

try:
    import win32gui  # type: ignore
except ImportError:
    win32gui = None


@dataclass(frozen=True)
class WindowRect:
    left: int
    top: int
    width: int
    height: int
    title: str = ""

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def sub_rect(self, rel_box: Tuple[float, float, float, float]) -> Tuple[int, int, int, int]:
        """Convert normalized (rx, ry, rw, rh) inside window to absolute (x1, y1, x2, y2)."""
        rx, ry, rw, rh = rel_box
        x1 = int(round(self.left + rx * self.width))
        y1 = int(round(self.top + ry * self.height))
        x2 = int(round(self.left + (rx + rw) * self.width))
        y2 = int(round(self.top + (ry + rh) * self.height))
        return x1, y1, max(x1 + 2, x2), max(y1 + 2, y2)


class RoiConfig:
    """Stores relative ROI boxes and HSV thresholds for board & HUD parsing."""

    def __init__(self, data: Dict, save_path: Optional[Path] = None) -> None:
        self.data = data
        self.save_path = save_path

    @classmethod
    def load(
        cls,
        user_profile: Optional[Path] = None,
        default_profile: Optional[Path] = None,
    ) -> "RoiConfig":
        root = Path(__file__).resolve().parents[3]
        default_path = default_profile or (root / "data" / "default_roi.json")
        user_path = user_profile or (root / "config" / "roi_profile.json")

        base = json.loads(default_path.read_text(encoding="utf-8"))
        if user_path.exists():
            try:
                override = json.loads(user_path.read_text(encoding="utf-8"))
                base.update({k: v for k, v in override.items() if k != "regions"})
                if "regions" in override:
                    base["regions"].update(override["regions"])
            except Exception:
                pass
        return cls(data=base, save_path=user_path)

    def save(self) -> None:
        if self.save_path is None:
            return
        self.save_path.parent.mkdir(parents=True, exist_ok=True)
        self.save_path.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @property
    def window_keywords(self) -> List[str]:
        return list(self.data.get("window_keywords", ["绝区零", "ZenlessZoneZero"]))

    @property
    def board_cols(self) -> int:
        return int(self.data.get("board_cols", 12))

    @property
    def board_rows(self) -> int:
        return int(self.data.get("board_rows", 10))

    def get_region(self, name: str) -> Tuple[float, float, float, float]:
        box = self.data["regions"][name]
        return float(box[0]), float(box[1]), float(box[2]), float(box[3])

    def set_region(self, name: str, rel_box: Tuple[float, float, float, float]) -> None:
        self.data.setdefault("regions", {})[name] = [round(float(v), 5) for v in rel_box]


def imread_unicode(path: Path) -> np.ndarray:
    """Read image safely on Windows even when path contains non-ASCII characters."""
    buf = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(f"Failed to decode image: {path}")
    return img


class ScreenCapturer:
    """Locates the ZZZ game window and captures regions without memory access."""

    def __init__(self, roi: RoiConfig) -> None:
        self.roi = roi

    def find_game_window(self) -> Optional[WindowRect]:
        if win32gui is None:
            return None
        keywords = [k.lower() for k in self.roi.window_keywords]
        matched: List[WindowRect] = []

        def _enum_cb(hwnd: int, _extra: object) -> None:
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = win32gui.GetWindowText(hwnd) or ""
            if not title:
                return
            low = title.lower()
            if any(k in low for k in keywords):
                try:
                    if win32gui.IsIconic(hwnd):
                        return
                    c_left, c_top, c_right, c_bottom = win32gui.GetClientRect(hwnd)
                    w = c_right - c_left
                    h = c_bottom - c_top
                    if w < 300 or h < 200:
                        return
                    sx, sy = win32gui.ClientToScreen(hwnd, (0, 0))
                    if sx < -10000 or sy < -10000:
                        return
                    matched.append(WindowRect(left=sx, top=sy, width=w, height=h, title=title))
                except Exception:
                    return

        try:
            win32gui.EnumWindows(_enum_cb, None)
        except Exception:
            return None

        if not matched:
            return None
        # Prefer the largest matching client window
        matched.sort(key=lambda r: r.width * r.height, reverse=True)
        return matched[0]

    def primary_screen_rect(self) -> WindowRect:
        """Query primary monitor geometry without performing a full screen capture."""
        if mss is not None:
            try:
                mss_cls = getattr(mss, "MSS", mss.mss)
                with mss_cls() as sct:
                    mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                    return WindowRect(
                        left=int(mon["left"]),
                        top=int(mon["top"]),
                        width=int(mon["width"]),
                        height=int(mon["height"]),
                        title="PrimaryScreen",
                    )
            except Exception:
                pass
        if sys.platform == "win32":
            try:
                user32 = ctypes.windll.user32
                w = int(user32.GetSystemMetrics(0))
                h = int(user32.GetSystemMetrics(1))
                if w > 0 and h > 0:
                    return WindowRect(left=0, top=0, width=w, height=h, title="PrimaryScreen")
            except Exception:
                pass
        try:
            img = ImageGrab.grab()
            w, h = img.size
            return WindowRect(left=0, top=0, width=w, height=h, title="PrimaryScreen")
        except Exception:
            return WindowRect(left=0, top=0, width=1920, height=1080, title="FallbackScreen")

    def target_rect(self) -> Tuple[WindowRect, bool]:
        """Return (WindowRect, found_game_window)."""
        win = self.find_game_window()
        if win is not None:
            return win, True
        return self.primary_screen_rect(), False

    def capture_bbox(self, bbox: Tuple[int, int, int, int]) -> np.ndarray:
        """Capture absolute screen bbox (x1, y1, x2, y2) as BGR numpy array with fallback."""
        x1, y1, x2, y2 = bbox
        w = max(2, x2 - x1)
        h = max(2, y2 - y1)
        errors: List[str] = []

        if mss is not None:
            try:
                mss_cls = getattr(mss, "MSS", mss.mss)
                with mss_cls() as sct:
                    raw = sct.grab({"left": x1, "top": y1, "width": w, "height": h})
                    arr = np.asarray(raw, dtype=np.uint8)
                    return arr[:, :, :3].copy()  # BGRA -> BGR
            except Exception as exc:
                errors.append(f"mss: {exc}")

        try:
            pil_img = ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True)
            rgb = np.asarray(pil_img, dtype=np.uint8)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        except Exception as exc:
            errors.append(f"PIL: {exc}")

        raise RuntimeError(
            "屏幕截取失败（若《绝区零》以管理员权限运行或独占全屏，请右键以管理员身份运行 HUD，并将游戏切换为无边框窗口；也可点「读截图」直接识别）"
            f" [{' | '.join(errors)}]"
        )

    def capture_named_regions(
        self,
        region_names: Tuple[str, ...] = ("board", "reference_range", "current_bid", "clues"),
    ) -> Tuple[Dict[str, np.ndarray], WindowRect, bool]:
        """Capture window once and slice out all requested ROI regions."""
        rect, found_game = self.target_rect()
        full_bgr = self.capture_bbox((rect.left, rect.top, rect.right, rect.bottom))
        crops: Dict[str, np.ndarray] = {}
        fh, fw = full_bgr.shape[:2]
        for name in region_names:
            rx, ry, rw, rh = self.roi.get_region(name)
            x1 = max(0, min(fw - 1, int(round(rx * fw))))
            y1 = max(0, min(fh - 1, int(round(ry * fh))))
            x2 = max(x1 + 1, min(fw, int(round((rx + rw) * fw))))
            y2 = max(y1 + 1, min(fh, int(round((ry + rh) * fh))))
            crops[name] = full_bgr[y1:y2, x1:x2].copy()
        return crops, rect, found_game
