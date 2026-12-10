"""High-risk One-Dragon autopilot FSM with red-warning unlock gate, Dry-Run, and F11 fail-safe."""

from __future__ import annotations

import json
import math
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from ..models import ValuationResult, Venue
from ..vision.capture import ScreenCapturer, WindowRect
from .win32_input import get_cursor_pos, is_target_foreground, send_left_click


class AutopilotMode(str, Enum):
    DRY_RUN = "DRY_RUN"
    LIVE_AUTO = "LIVE_AUTO"


class AutopilotStage(str, Enum):
    IDLE = "IDLE"
    LOBBY = "LOBBY"
    READY = "READY"
    CLUE_PHASE = "CLUE_PHASE"
    FINAL_BID = "FINAL_BID"
    SETTLEMENT = "SETTLEMENT"
    PAUSED_BACKGROUND = "PAUSED_BACKGROUND"
    EMERGENCY_STOPPED = "EMERGENCY_STOPPED"


@dataclass
class AutopilotConfig:
    b_star_margin_ratio: float = 0.95
    max_bids_per_match: int = 5
    max_matches_per_session: int = 20
    pre_bid_fuse_ms: int = 45
    human_mouse_abort_px: int = 85
    loop_interval_sec: float = 1.25
    buttons: Dict[str, Tuple[float, float]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "AutopilotConfig":
        root = Path(__file__).resolve().parents[3]
        cfg_path = path or (root / "data" / "default_autopilot.json")
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        sec = raw.get("safety", {})
        btns = {k: (float(v[0]), float(v[1])) for k, v in raw.get("buttons", {}).items()}
        return cls(
            b_star_margin_ratio=float(sec.get("b_star_margin_ratio", 0.95)),
            max_bids_per_match=int(sec.get("max_bids_per_match", 5)),
            max_matches_per_session=int(sec.get("max_matches_per_session", 20)),
            pre_bid_fuse_ms=int(sec.get("pre_bid_fuse_ms", 45)),
            human_mouse_abort_px=int(sec.get("human_mouse_abort_px", 85)),
            loop_interval_sec=float(sec.get("loop_interval_sec", 1.25)),
            buttons=btns,
        )


@dataclass
class AutopilotStatus:
    running: bool = False
    mode: str = AutopilotMode.DRY_RUN.value
    stage: str = AutopilotStage.IDLE.value
    matches_done: int = 0
    bids_this_match: int = 0
    last_action: str = "未启动（默认锁定）"
    logs: List[str] = field(default_factory=list)


class AutopilotController:
    """Managed foreground One-Dragon FSM with explicit risk acknowledgment & fail-safes."""

    def __init__(
        self,
        capturer: ScreenCapturer,
        evaluate_fn: Callable[[], Optional[ValuationResult]],
        venue_fn: Callable[[], Venue],
        on_log: Optional[Callable[[str], None]] = None,
        config: Optional[AutopilotConfig] = None,
    ) -> None:
        self.capturer = capturer
        self.evaluate_fn = evaluate_fn
        self.venue_fn = venue_fn
        self.on_log = on_log
        self.config = config or AutopilotConfig.load()

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_bot_xy: Optional[Tuple[int, int]] = None
        self.status = AutopilotStatus()

    def start(self, mode: AutopilotMode, risk_acknowledged: bool) -> None:
        """Start autopilot. LIVE_AUTO strictly requires risk_acknowledged=True."""
        if mode == AutopilotMode.LIVE_AUTO and not risk_acknowledged:
            raise PermissionError("必须先勾选红色高风险免责确认框，方可解锁真实一条龙托管模式！")
        if self._thread is not None and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._last_bot_xy = None
        self.status.running = True
        self.status.mode = mode.value
        self.status.stage = AutopilotStage.LOBBY.value
        self.status.matches_done = 0
        self.status.bids_this_match = 0
        self._append_log(
            f"启动托管 [{mode.value}] | 安全上限={self.config.b_star_margin_ratio:.2f}×B* | "
            f"单局弹药={self.config.max_bids_per_match} | F11随时急停"
        )
        self._thread = threading.Thread(
            target=self._run_loop, args=(mode,), name="zzz-autopilot", daemon=True
        )
        self._thread.start()

    def emergency_stop(self, reason: str = "用户触发急停(F11)") -> None:
        self._stop_event.set()
        self.status.running = False
        self.status.stage = AutopilotStage.EMERGENCY_STOPPED.value
        self._append_log(f"⛔ 急停触发：{reason}")

    def _append_log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self.status.last_action = msg
        self.status.logs.append(line)
        if len(self.status.logs) > 80:
            self.status.logs = self.status.logs[-80:]
        if self.on_log is not None:
            try:
                self.on_log(line)
            except Exception:
                pass

    def _check_human_mouse_failsafe(self) -> bool:
        """Abort immediately if human physically moves the mouse away from last bot click."""
        if self._last_bot_xy is None:
            return True
        cx, cy = get_cursor_pos()
        dist = math.hypot(cx - self._last_bot_xy[0], cy - self._last_bot_xy[1])
        if dist >= self.config.human_mouse_abort_px:
            self.emergency_stop(f"检测到人工移动鼠标({dist:.0f}px)，自动交还控制权")
            return False
        return True

    def _click_named(self, mode: AutopilotMode, rect: WindowRect, btn_name: str, desc: str) -> bool:
        rel = self.config.buttons.get(btn_name)
        if rel is None:
            self._append_log(f"跳过未知按钮坐标：{btn_name}")
            return False
        ax = int(round(rect.left + rel[0] * rect.width))
        ay = int(round(rect.top + rel[1] * rect.height))

        if mode == AutopilotMode.DRY_RUN:
            self._append_log(f"[演练 Dry-Run] 模拟点击 {desc} ({btn_name}) @ ({ax}, {ay})")
            return True

        if not self._check_human_mouse_failsafe():
            return False
        if not is_target_foreground(self.capturer.roi.window_keywords):
            self.status.stage = AutopilotStage.PAUSED_BACKGROUND.value
            self._append_log("游戏窗口不在前台，暂停真实点击")
            return False

        # 45ms pre-action fuse check
        time.sleep(max(0.01, self.config.pre_bid_fuse_ms / 1000.0))
        if self._stop_event.is_set():
            return False

        ok = send_left_click(ax, ay)
        if ok:
            self._last_bot_xy = (ax, ay)
            self._append_log(f"[实操] 已点击 {desc} @ ({ax}, {ay})")
        return ok

    def decide_bid_action(self, res: ValuationResult) -> Tuple[str, str]:
        """Pure decision logic: decide ('bid_big'|'bid_small'|'pass_bid'|'wait', explanation)."""
        if res.block_count == 0 or res.optimal_bid_cap <= 0:
            return "wait", "未检出有效盘面，等待识别"

        safe_cap = res.optimal_bid_cap * self.config.b_star_margin_ratio
        if self.status.bids_this_match >= self.config.max_bids_per_match:
            return "pass_bid", f"已用尽单局 {self.config.max_bids_per_match} 次出价弹药，停止跟价"

        if res.current_bid >= safe_cap:
            return (
                "pass_bid",
                f"当前叫价 {res.current_bid/10000:.1f}万 >= 安全止损 {safe_cap/10000:.1f}万，弃标吃25%分红",
            )

        gap = safe_cap - res.current_bid
        v_cfg = self.capturer.roi
        _ = v_cfg
        big_step = 2_000_000.0 if res.venue == Venue.TYCOON else (500_000.0 if res.venue == Venue.NOUVEAU else 200_000.0)
        small_step = 500_000.0 if res.venue == Venue.TYCOON else (100_000.0 if res.venue == Venue.NOUVEAU else 50_000.0)

        if gap >= big_step * 1.15:
            return "bid_big", f"剩余安全空间 {gap/10000:.1f}万，执行大档加价 (+{big_step/10000:g}万)"
        if gap >= small_step:
            return "bid_small", f"剩余安全空间 {gap/10000:.1f}万，执行小档稳健加价 (+{small_step/10000:g}万)"
        return "pass_bid", f"剩余空间 {gap/10000:.1f}万 不足最小加价档，熔断弃标"

    def _run_loop(self, mode: AutopilotMode) -> None:
        try:
            while not self._stop_event.is_set():
                if self.status.matches_done >= self.config.max_matches_per_session:
                    self._append_log(f"已达本次会话最大局数上限 ({self.config.max_matches_per_session})，自动停止")
                    break

                rect, found_game = self.capturer.target_rect()
                if mode == AutopilotMode.LIVE_AUTO and not found_game:
                    self.status.stage = AutopilotStage.PAUSED_BACKGROUND.value
                    self._append_log("未检测到《绝区零》前台窗口，等待窗口就绪...")
                    self._stop_event.wait(self.config.loop_interval_sec)
                    continue

                res = self.evaluate_fn()
                if res is not None and res.block_count > 0:
                    self.status.stage = AutopilotStage.FINAL_BID.value
                    action, reason = self.decide_bid_action(res)
                    self._append_log(f"博弈判定：{reason}")
                    if action in ("bid_small", "bid_big"):
                        if self._click_named(mode, rect, action, "竞拍加价"):
                            self.status.bids_this_match += 1
                    elif action == "pass_bid":
                        self._click_named(mode, rect, "pass_bid", "放弃跟价/等待分红")
                else:
                    self.status.stage = AutopilotStage.LOBBY.value
                    venue_btn = f"venue_{self.venue_fn().value}"
                    self._click_named(mode, rect, venue_btn, "确认场次")
                    if not self._stop_event.is_set():
                        self._click_named(mode, rect, "start_match", "匹配/继续")
                        self.status.bids_this_match = 0

                self._stop_event.wait(self.config.loop_interval_sec)
        except Exception as exc:
            self._append_log(f"托管异常中止：{exc}")
        finally:
            self.status.running = False
            if self.status.stage != AutopilotStage.EMERGENCY_STOPPED.value:
                self.status.stage = AutopilotStage.IDLE.value
