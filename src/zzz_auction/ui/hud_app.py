"""Topmost transparent cyber-styled HUD v0.2 with B* solver, X-ray board, WDA anti-capture, and LAN mirror."""

from __future__ import annotations

import threading
import tkinter as tk
import traceback
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, List, Optional, Tuple

from ..automation import AutopilotController, AutopilotMode
from ..calibrator import calibrate_tier_priors
from ..catalog import ItemCatalog
from ..engine import ValuationEngine
from ..hotkeys import GlobalHotkeyManager, load_hotkey_config
from ..ledger import IncomeLedger
from ..models import (
    BoardBlock,
    CHARACTER_PROFILES,
    ClueConstraints,
    RARITY_COLORS,
    RARITY_LABELS,
    Rarity,
    VENUE_LABELS,
    ValuationResult,
    Venue,
)
from ..replay import MatchReplayStore
from ..vision.board_parser import BoardParseResult, BoardParser, draw_debug_overlay, render_synthetic_board
from ..vision.capture import RoiConfig, ScreenCapturer, imread_unicode
from ..vision.ocr_clues import (
    ClueOcrReader,
    parse_clue_lines,
    parse_price_range,
    parse_single_price,
    validate_constraints_consistency,
)
from ..web_mirror import LanWebMirror
from .overlay_win32 import enable_dpi_awareness, set_click_through, set_exclude_from_capture
from .roi_calibrator import RoiCalibratorOverlay


# ZZZ-inspired cyber industrial dark palette
BG_MAIN = "#0D1015"
BG_CARD = "#151A23"
BG_INPUT = "#1E2532"
BORDER_SUBTLE = "#263042"
TEXT_PRIMARY = "#F1F5F9"
TEXT_MUTED = "#94A3B8"
ACCENT_YELLOW = "#F2D600"
ACCENT_CYAN = "#00D4FF"
STATUS_BUY = "#22C55E"
STATUS_CAUTION = "#F59E0B"
STATUS_PASS = "#EF4444"

CLICK_CYCLE: List[Rarity] = [
    Rarity.UNKNOWN,
    Rarity.C,
    Rarity.B,
    Rarity.A,
    Rarity.S,
    Rarity.Z,
    Rarity.EMPTY,
]


def fmt_coin(val: float) -> str:
    abs_v = abs(val)
    sign = "-" if val < 0 else ""
    if abs_v >= 10000:
        return f"{sign}{abs_v / 10000:.1f}万"
    return f"{sign}{abs_v:,.0f}"


def build_demo_scenario() -> Tuple[List[BoardBlock], Venue, float, float, str, str, str]:
    """Create a realistic 341-catalog Tycoon-venue scenario for offline testing & demo."""
    blocks = [
        BoardBlock(1, 0, 0, 2, 2, Rarity.Z),       # Possible 4M jackpot or Z trap
        BoardBlock(2, 0, 3, 2, 3, Rarity.S),
        BoardBlock(3, 0, 6, 2, 2, Rarity.A),
        BoardBlock(4, 0, 9, 2, 1, Rarity.B),
        BoardBlock(5, 3, 0, 3, 4, Rarity.UNKNOWN), # Structural invariant: 3x4 is Z/S only!
        BoardBlock(6, 3, 5, 2, 2, Rarity.UNKNOWN),
        BoardBlock(7, 4, 8, 2, 2, Rarity.S),
        BoardBlock(8, 7, 4, 2, 2, Rarity.A),
        BoardBlock(9, 7, 7, 1, 2, Rarity.C),
        BoardBlock(10, 7, 9, 2, 2, Rarity.UNKNOWN),
    ]
    return blocks, Venue.TYCOON, 2400000.0, 120000.0, "180万~620万", "共有2件Z级藏品", "卡芙卡"


class ZzzAuctionHudApp:
    """Main transparent topmost HUD application (v0.2)."""

    def __init__(self, demo_mode: bool = False) -> None:
        enable_dpi_awareness()
        self.root_dir = Path(__file__).resolve().parents[3]
        self.catalog = ItemCatalog.load_default()
        self.engine = ValuationEngine(self.catalog)
        self.roi = RoiConfig.load()
        self.capturer = ScreenCapturer(self.roi)
        self.parser = BoardParser(self.roi)
        self.ocr = ClueOcrReader()
        self.ledger = IncomeLedger(self.root_dir / "user_data" / "ledger.sqlite3")
        self.replays = MatchReplayStore(self.root_dir / "user_data" / "replays")
        self.hotkey_cfg = load_hotkey_config(self.root_dir / "config" / "hud_config.json")
        self.web_mirror = LanWebMirror(self._export_mirror_state, port=18765)
        self.autopilot = AutopilotController(
            capturer=self.capturer,
            evaluate_fn=lambda: self.last_result,
            venue_fn=lambda: Venue(self.var_venue.get()),
            on_log=self._on_autopilot_log,
        )

        self.rows = self.roi.board_rows
        self.cols = self.roi.board_cols
        self.grid: List[List[Rarity]] = [
            [Rarity.EMPTY for _ in range(self.cols)] for _ in range(self.rows)
        ]
        self.blocks: List[BoardBlock] = []
        self.last_result: Optional[ValuationResult] = None
        self._last_board_bgr = None
        self._last_parsed: Optional[BoardParseResult] = None
        self._mirror_snapshot: Dict[str, Any] = {}

        self.click_through = False
        self.hidden_mode = False
        self.anti_capture = True
        self.compact_mode = False
        self.auto_poll = False
        self.ocr_enabled = False  # Off by default during auto-poll so UI stays ultra-smooth; toggle on anytime
        self._capture_busy = False
        self._poll_job: Optional[str] = None
        self._drag_offset = (0, 0)
        self._cell_rect_ids: List[List[int]] = []
        self._overlay_ids: List[int] = []

        self.root = tk.Tk()
        self.root.title("ZZZ Auction HUD v0.2")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.92)
        self.root.configure(bg=BG_MAIN)
        self.root.geometry("450x780+36+32")
        self.root.report_callback_exception = self._handle_tk_exception
        ico_path = self.root_dir / "assets" / "zzz_hud.ico"
        if ico_path.exists():
            try:
                self.root.iconbitmap(default=str(ico_path))
            except Exception:
                pass

        self._init_vars()
        self._build_ui()
        # Hide HUD from screen capture by default so F9 never captures the HUD itself!
        set_exclude_from_capture(self.root, self.anti_capture)
        self._setup_hotkeys()

        if demo_mode:
            self.load_demo_board()
        else:
            self._redraw_board_canvas()
            self._recalculate()

    def _init_vars(self) -> None:
        self.var_venue = tk.StringVar(value=Venue.TYCOON.value)
        self.var_character = tk.StringVar(value="卡芙卡")
        self.var_bid = tk.StringVar(value="0")
        self.var_clue_cost = tk.StringVar(value="0")
        self.var_ref_range = tk.StringVar(value="")
        self.var_clue_text = tk.StringVar(value="")
        self.var_alpha = tk.DoubleVar(value=0.92)
        self.var_status = tk.StringVar(
            value=f"已载入 {len(self.catalog.items)} 件全量图鉴 | 防自拍已开启"
        )
        # Ledger form variables
        self.var_led_outcome = tk.StringVar(value="WON")
        self.var_led_actual = tk.StringVar(value="0")
        self.var_led_rebate = tk.StringVar(value="0")
        self.var_led_note = tk.StringVar(value="")
        # Calibration micro-form
        self.var_cal_rarity = tk.StringVar(value="S")
        self.var_cal_area = tk.StringVar(value="4")
        self.var_cal_price = tk.StringVar(value="")
        # High-risk autopilot vars
        self.var_auto_risk_ok = tk.BooleanVar(value=False)
        self.var_auto_mode = tk.StringVar(value=AutopilotMode.DRY_RUN.value)
        self.var_auto_margin = tk.StringVar(value="0.95")
        self.var_auto_max_bids = tk.StringVar(value="5")
        self.var_auto_max_matches = tk.StringVar(value="20")

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG_MAIN, highlightbackground=ACCENT_YELLOW, highlightthickness=1)
        outer.pack(fill=tk.BOTH, expand=True)

        # --- Title bar (draggable) ---
        self.title_bar = tk.Frame(outer, bg="#111620", height=32)
        self.title_bar.pack(fill=tk.X)
        self.title_bar.bind("<ButtonPress-1>", self._start_drag)
        self.title_bar.bind("<B1-Motion>", self._on_drag)

        self.lbl_title = tk.Label(
            self.title_bar,
            text="⚡ ZZZ 拍卖大亨 HUD v0.2",
            bg="#111620",
            fg=ACCENT_YELLOW,
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=8,
        )
        self.lbl_title.pack(side=tk.LEFT, pady=4)
        self.lbl_title.bind("<ButtonPress-1>", self._start_drag)
        self.lbl_title.bind("<B1-Motion>", self._on_drag)

        tk.Button(
            self.title_bar,
            text="✕",
            bg="#111620",
            fg=TEXT_MUTED,
            activebackground=STATUS_PASS,
            activeforeground="white",
            bd=0,
            font=("Consolas", 10, "bold"),
            padx=7,
            command=self._on_close,
        ).pack(side=tk.RIGHT)

        self.btn_compact = tk.Button(
            self.title_bar,
            text="迷你",
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            bd=0,
            font=("Microsoft YaHei UI", 8),
            padx=5,
            command=self.toggle_compact_mode,
        )
        self.btn_compact.pack(side=tk.RIGHT, padx=2, pady=4)

        self.btn_web = tk.Button(
            self.title_bar,
            text="副屏",
            bg=BG_INPUT,
            fg=TEXT_MUTED,
            bd=0,
            font=("Microsoft YaHei UI", 8),
            padx=5,
            command=self.toggle_web_mirror,
        )
        self.btn_web.pack(side=tk.RIGHT, padx=2, pady=4)

        self.btn_anti_cap = tk.Button(
            self.title_bar,
            text="隐身",
            bg="#143528",
            fg=STATUS_BUY,
            bd=0,
            font=("Microsoft YaHei UI", 8, "bold"),
            padx=5,
            command=self.toggle_anti_capture,
        )
        self.btn_anti_cap.pack(side=tk.RIGHT, padx=2, pady=4)

        self.btn_through = tk.Button(
            self.title_bar,
            text="穿透",
            bg=BG_INPUT,
            fg=ACCENT_CYAN,
            bd=0,
            font=("Microsoft YaHei UI", 8),
            padx=5,
            command=self.toggle_click_through,
        )
        self.btn_through.pack(side=tk.RIGHT, padx=2, pady=4)

        # --- Compact mini-strip ---
        self.mini_bar = tk.Frame(outer, bg=BG_CARD, padx=8, pady=6)
        self.lbl_mini = tk.Label(
            self.mini_bar,
            text="B*: -- | P50: -- | 盈利: --",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Consolas", 10, "bold"),
            anchor="w",
        )
        self.lbl_mini.pack(fill=tk.X)

        # --- Main body container ---
        self.body = tk.Frame(outer, bg=BG_MAIN)
        self.body.pack(fill=tk.BOTH, expand=True)

        tab_bar = tk.Frame(self.body, bg="#111620", pady=4, padx=6)
        tab_bar.pack(fill=tk.X)
        self.btn_tab_hud = tk.Button(
            tab_bar,
            text="📊 实时估价",
            bg=ACCENT_YELLOW,
            fg="#0D1015",
            bd=0,
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=10,
            pady=3,
            command=lambda: self._switch_tab("hud"),
        )
        self.btn_tab_hud.pack(side=tk.LEFT, padx=(0, 4))

        self.btn_tab_ledger = tk.Button(
            tab_bar,
            text="💰 账本",
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            bd=0,
            font=("Microsoft YaHei UI", 9),
            padx=9,
            pady=3,
            command=lambda: self._switch_tab("ledger"),
        )
        self.btn_tab_ledger.pack(side=tk.LEFT, padx=(0, 4))

        self.btn_tab_auto = tk.Button(
            tab_bar,
            text="⚠️ 一条龙",
            bg="#361217",
            fg="#FCA5A5",
            bd=0,
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=9,
            pady=3,
            command=lambda: self._switch_tab("auto"),
        )
        self.btn_tab_auto.pack(side=tk.LEFT)

        tk.Label(tab_bar, text="透明", bg="#111620", fg=TEXT_MUTED, font=("Microsoft YaHei UI", 8)).pack(
            side=tk.RIGHT, padx=(4, 2)
        )
        tk.Scale(
            tab_bar,
            from_=0.45,
            to=1.0,
            resolution=0.05,
            orient=tk.HORIZONTAL,
            variable=self.var_alpha,
            showvalue=False,
            length=60,
            bg="#111620",
            troughcolor=BG_INPUT,
            highlightthickness=0,
            command=self._on_alpha_change,
        ).pack(side=tk.RIGHT)

        self.page_hud = tk.Frame(self.body, bg=BG_MAIN, padx=8, pady=6)
        self.page_ledger = tk.Frame(self.body, bg=BG_MAIN, padx=8, pady=6)
        self.page_auto = tk.Frame(self.body, bg=BG_MAIN, padx=8, pady=6)
        self._build_hud_page(self.page_hud)
        self._build_ledger_page(self.page_ledger)
        self._build_autopilot_page(self.page_auto)
        self.page_hud.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            outer,
            textvariable=self.var_status,
            bg="#0A0D12",
            fg=TEXT_MUTED,
            font=("Microsoft YaHei UI", 8),
            anchor="w",
            padx=8,
            pady=3,
        ).pack(fill=tk.X, side=tk.BOTTOM)

    def _build_hud_page(self, parent: tk.Frame) -> None:
        # Row 1: Venue + Character + Capture controls
        ctrl = tk.Frame(parent, bg=BG_MAIN)
        ctrl.pack(fill=tk.X, pady=(0, 5))

        for v in (Venue.PUBLIC, Venue.NOUVEAU, Venue.TYCOON):
            tk.Radiobutton(
                ctrl,
                text=VENUE_LABELS[v],
                value=v.value,
                variable=self.var_venue,
                indicatoron=False,
                bg=BG_INPUT,
                fg=TEXT_PRIMARY,
                selectcolor=ACCENT_YELLOW,
                activebackground=ACCENT_YELLOW,
                bd=0,
                padx=6,
                pady=3,
                font=("Microsoft YaHei UI", 8, "bold"),
                command=self._recalculate,
            ).pack(side=tk.LEFT, padx=(0, 2))

        char_menu = ttk.Combobox(
            ctrl,
            textvariable=self.var_character,
            values=list(CHARACTER_PROFILES.keys()),
            state="readonly",
            width=7,
            font=("Microsoft YaHei UI", 8),
        )
        char_menu.pack(side=tk.LEFT, padx=(4, 0))
        char_menu.bind("<<ComboboxSelected>>", lambda _e: self._on_character_change())

        self.btn_auto = tk.Button(
            ctrl,
            text="自动:关",
            bg=BG_INPUT,
            fg=TEXT_MUTED,
            bd=0,
            padx=6,
            pady=3,
            font=("Microsoft YaHei UI", 8),
            command=self.toggle_auto_poll,
        )
        self.btn_auto.pack(side=tk.RIGHT, padx=(3, 0))

        tk.Button(
            ctrl,
            text="识图(F9)",
            bg="#0EA5E9",
            fg="#05070B",
            bd=0,
            padx=7,
            pady=3,
            font=("Microsoft YaHei UI", 8, "bold"),
            command=self.capture_and_evaluate,
        ).pack(side=tk.RIGHT, padx=2)

        # Row 2: Secondary tools
        tools = tk.Frame(parent, bg=BG_MAIN)
        tools.pack(fill=tk.X, pady=(0, 5))
        self.btn_ocr = tk.Button(
            tools,
            text="OCR:关",
            bg=BG_INPUT,
            fg=TEXT_MUTED,
            bd=0,
            padx=6,
            pady=2,
            font=("Microsoft YaHei UI", 8),
            command=self.toggle_ocr,
        )
        self.btn_ocr.pack(side=tk.LEFT, padx=(0, 4))

        for txt, cmd in (
            ("校准(F10)", self.open_calibrator),
            ("读截图", self.load_image_file),
            ("调试图", self.save_debug_capture),
            ("演练", self.load_demo_board),
            ("清空", self.clear_board),
        ):
            tk.Button(
                tools,
                text=txt,
                bg=BG_INPUT,
                fg=TEXT_PRIMARY,
                bd=0,
                padx=7,
                pady=2,
                font=("Microsoft YaHei UI", 8),
                command=cmd,
            ).pack(side=tk.LEFT, padx=(0, 4))

        # Character skill tip banner
        self.lbl_char_tip = tk.Label(
            parent,
            text="",
            bg="#10151E",
            fg=ACCENT_CYAN,
            font=("Microsoft YaHei UI", 8),
            anchor="w",
            padx=6,
            pady=2,
        )
        self.lbl_char_tip.pack(fill=tk.X, pady=(0, 5))
        self._update_character_tip()

        # --- 4 Valuation KPI Cards ---
        kpi_frame = tk.Frame(parent, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=7, pady=6)
        kpi_frame.pack(fill=tk.X, pady=(0, 5))

        cards = tk.Frame(kpi_frame, bg=BG_CARD)
        cards.pack(fill=tk.X)
        self.lbl_bstar = self._make_kpi_box(cards, "最优止损 B*", "--", ACCENT_CYAN)
        self.lbl_p25 = self._make_kpi_box(cards, "保险 P25", "--", STATUS_BUY)
        self.lbl_p50 = self._make_kpi_box(cards, "预期 P50", "--", ACCENT_YELLOW)
        self.lbl_jackpot = self._make_kpi_box(cards, "400w/刺客", "--", "#FF4D6D")

        self.lbl_range_stats = tk.Label(
            kpi_frame,
            text="P10~P90: --  |  均值: --  |  样本: --",
            bg=BG_CARD,
            fg=TEXT_MUTED,
            font=("Consolas", 8),
            anchor="w",
        )
        self.lbl_range_stats.pack(fill=tk.X, pady=(4, 2))

        self.lbl_bid_plan = tk.Label(
            kpi_frame,
            text="",
            bg=BG_CARD,
            fg=ACCENT_YELLOW,
            font=("Microsoft YaHei UI", 8, "bold"),
            anchor="w",
        )
        self.lbl_bid_plan.pack(fill=tk.X, pady=(0, 2))

        self.lbl_early_snipe = tk.Label(
            kpi_frame,
            text="",
            bg=BG_CARD,
            fg=ACCENT_CYAN,
            font=("Microsoft YaHei UI", 8),
            anchor="w",
        )
        self.lbl_early_snipe.pack(fill=tk.X, pady=(0, 2))

        ev_row = tk.Frame(kpi_frame, bg="#10151E", padx=6, pady=4)
        ev_row.pack(fill=tk.X, pady=(1, 4))
        self.lbl_profit_prob = tk.Label(
            ev_row,
            text="盈利概率: --",
            bg="#10151E",
            fg=ACCENT_CYAN,
            font=("Microsoft YaHei UI", 9, "bold"),
        )
        self.lbl_profit_prob.pack(side=tk.LEFT)

        self.lbl_ev = tk.Label(
            ev_row,
            text="期望净收: --",
            bg="#10151E",
            fg=TEXT_PRIMARY,
            font=("Consolas", 8, "bold"),
        )
        self.lbl_ev.pack(side=tk.RIGHT)

        self.lbl_recommend = tk.Label(
            kpi_frame,
            text="等待盘面数据...",
            bg="#1E2532",
            fg=TEXT_PRIMARY,
            font=("Microsoft YaHei UI", 8, "bold"),
            wraplength=405,
            justify="left",
            padx=6,
            pady=4,
            anchor="w",
        )
        self.lbl_recommend.pack(fill=tk.X)

        # --- Inputs ---
        inp_card = tk.Frame(parent, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=8, pady=5)
        inp_card.pack(fill=tk.X, pady=(0, 5))

        row_a = tk.Frame(inp_card, bg=BG_CARD)
        row_a.pack(fill=tk.X, pady=(0, 3))
        self._make_inline_input(row_a, "当前出价", self.var_bid, width=11)
        self._make_inline_input(row_a, "线索费", self.var_clue_cost, width=9)

        row_b = tk.Frame(inp_card, bg=BG_CARD)
        row_b.pack(fill=tk.X, pady=(0, 4))
        self._make_inline_input(row_b, "官方区间", self.var_ref_range, width=13)
        self._make_inline_input(row_b, "神级线索", self.var_clue_text, width=17)

        tk.Button(
            inp_card,
            text="立即重算（支持：单格均价10万 / Z=2 / 最高S级 / 排除工业物资）",
            bg=ACCENT_YELLOW,
            fg="#0D1015",
            bd=0,
            font=("Microsoft YaHei UI", 8, "bold"),
            pady=3,
            command=self._recalculate,
        ).pack(fill=tk.X)

        # --- Interactive X-Ray 12x10 Board Preview ---
        board_card = tk.Frame(parent, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=8, pady=5)
        board_card.pack(fill=tk.BOTH, expand=True, pady=(0, 4))

        hdr = tk.Frame(board_card, bg=BG_CARD)
        hdr.pack(fill=tk.X, pady=(0, 3))
        tk.Label(
            hdr,
            text="12×10 透视盘面（块内显示均价 | 左键改品质 / 右键清空）",
            bg=BG_CARD,
            fg=TEXT_MUTED,
            font=("Microsoft YaHei UI", 8),
        ).pack(side=tk.LEFT)

        self.lbl_block_summary = tk.Label(
            hdr,
            text="0 块",
            bg=BG_CARD,
            fg=ACCENT_CYAN,
            font=("Consolas", 8, "bold"),
        )
        self.lbl_block_summary.pack(side=tk.RIGHT)

        self.cell_px = 28
        self.board_canvas = tk.Canvas(
            board_card,
            width=self.cols * self.cell_px + 2,
            height=self.rows * self.cell_px + 2,
            bg="#0A0D12",
            highlightthickness=0,
            cursor="hand2",
        )
        self.board_canvas.pack(anchor="center")
        self.board_canvas.bind("<Button-1>", self._on_board_left_click)
        self.board_canvas.bind("<Button-3>", self._on_board_right_click)

        leg = tk.Frame(board_card, bg=BG_CARD)
        leg.pack(fill=tk.X, pady=(3, 0))
        for r in (Rarity.UNKNOWN, Rarity.C, Rarity.B, Rarity.A, Rarity.S, Rarity.Z):
            tk.Label(
                leg,
                text=f"■ {RARITY_LABELS[r]}",
                bg=BG_CARD,
                fg=RARITY_COLORS[r],
                font=("Microsoft YaHei UI", 8),
            ).pack(side=tk.LEFT, padx=3)

        self.lbl_risk = tk.Label(
            parent,
            text="风险提示：暂无高方差雷区",
            bg="#151A23",
            fg=TEXT_MUTED,
            font=("Microsoft YaHei UI", 8),
            wraplength=415,
            justify="left",
            anchor="w",
            padx=6,
            pady=3,
        )
        self.lbl_risk.pack(fill=tk.X)

    def _build_ledger_page(self, parent: tk.Frame) -> None:
        sum_card = tk.Frame(parent, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=8, pady=7)
        sum_card.pack(fill=tk.X, pady=(0, 6))
        self.lbl_led_summary = tk.Label(
            sum_card,
            text="累计净收益: 0 | 对局: 0 | 盈利局: 0% | 场均: 0",
            bg=BG_CARD,
            fg=ACCENT_YELLOW,
            font=("Microsoft YaHei UI", 9, "bold"),
            justify="left",
            anchor="w",
        )
        self.lbl_led_summary.pack(fill=tk.X)
        self.lbl_led_breakdown = tk.Label(
            sum_card,
            text="分场次统计：暂无记录",
            bg=BG_CARD,
            fg=TEXT_MUTED,
            font=("Microsoft YaHei UI", 8),
            justify="left",
            anchor="w",
        )
        self.lbl_led_breakdown.pack(fill=tk.X, pady=(3, 4))

        self.profit_chart = tk.Canvas(sum_card, height=48, bg="#0A0D12", highlightthickness=0)
        self.profit_chart.pack(fill=tk.X)

        # Record match form
        form = tk.Frame(parent, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=8, pady=6)
        form.pack(fill=tk.X, pady=(0, 6))
        tk.Label(
            form,
            text="记录本局结算（自动带入当前场次、角色、出价与线索费）",
            bg=BG_CARD,
            fg=ACCENT_CYAN,
            font=("Microsoft YaHei UI", 8, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 4))

        r1 = tk.Frame(form, bg=BG_CARD)
        r1.pack(fill=tk.X, pady=2)
        for code, lbl in (("WON", "中标开箱"), ("PASS_REBATE", "弃标吃25%返还"), ("PASS_ZERO", "停手未返")):
            tk.Radiobutton(
                r1,
                text=lbl,
                value=code,
                variable=self.var_led_outcome,
                bg=BG_CARD,
                fg=TEXT_PRIMARY,
                selectcolor=BG_INPUT,
                activebackground=BG_CARD,
                font=("Microsoft YaHei UI", 8),
            ).pack(side=tk.LEFT, padx=3)

        r2 = tk.Frame(form, bg=BG_CARD)
        r2.pack(fill=tk.X, pady=2)
        self._make_inline_input(r2, "开箱实得", self.var_led_actual, width=11)
        self._make_inline_input(r2, "返还金额", self.var_led_rebate, width=10)

        r3 = tk.Frame(form, bg=BG_CARD)
        r3.pack(fill=tk.X, pady=2)
        self._make_inline_input(r3, "备注", self.var_led_note, width=24)
        tk.Button(
            r3,
            text="记一笔",
            bg=STATUS_BUY,
            fg="#05070B",
            bd=0,
            font=("Microsoft YaHei UI", 8, "bold"),
            padx=10,
            pady=2,
            command=self._record_ledger_entry,
        ).pack(side=tk.RIGHT)

        # Bayesian calibration micro-box
        cal_box = tk.Frame(parent, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=8, pady=5)
        cal_box.pack(fill=tk.X, pady=(0, 6))
        self.lbl_cal_info = tk.Label(
            cal_box,
            text=f"先验自校准（341图鉴基线 + 已学习 {self.catalog.observation_count()} 条单品样本）",
            bg=BG_CARD,
            fg=TEXT_MUTED,
            font=("Microsoft YaHei UI", 8),
            anchor="w",
        )
        self.lbl_cal_info.pack(fill=tk.X, pady=(0, 3))
        cr = tk.Frame(cal_box, bg=BG_CARD)
        cr.pack(fill=tk.X)
        self._make_inline_input(cr, "品质", self.var_cal_rarity, width=4)
        self._make_inline_input(cr, "格数", self.var_cal_area, width=4)
        self._make_inline_input(cr, "实价", self.var_cal_price, width=10)
        tk.Button(
            cr,
            text="写入校准",
            bg=ACCENT_CYAN,
            fg="#05070B",
            bd=0,
            font=("Microsoft YaHei UI", 8, "bold"),
            padx=6,
            pady=2,
            command=self._record_calibration_sample,
        ).pack(side=tk.RIGHT)

        # History table
        list_card = tk.Frame(parent, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=6, pady=6)
        list_card.pack(fill=tk.BOTH, expand=True, pady=(0, 6))

        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Dark.Treeview",
            background=BG_MAIN,
            foreground=TEXT_PRIMARY,
            fieldbackground=BG_MAIN,
            rowheight=22,
            font=("Consolas", 8),
        )
        style.configure(
            "Dark.Treeview.Heading",
            background=BG_INPUT,
            foreground=ACCENT_YELLOW,
            font=("Microsoft YaHei UI", 8, "bold"),
        )

        cols = ("id", "venue", "outcome", "bid", "actual", "net")
        self.tree = ttk.Treeview(list_card, columns=cols, show="headings", style="Dark.Treeview", height=8)
        for col, heading, w in (
            ("id", "#", 28),
            ("venue", "场次", 52),
            ("outcome", "结果", 56),
            ("bid", "出价", 72),
            ("actual", "实得/返", 72),
            ("net", "净盈亏", 78),
        ):
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=w, anchor="center")
        self.tree.pack(fill=tk.BOTH, expand=True)

        act = tk.Frame(parent, bg=BG_MAIN)
        act.pack(fill=tk.X)
        for txt, cmd in (
            ("100局回测", self._run_backtest_popup),
            ("存复盘", self._save_replay_snapshot),
            ("先验校准", self._run_prior_calibration_popup),
            ("导出CSV", self._export_csv),
            ("导入图鉴", self._import_catalog),
            ("删除", self._delete_selected_match),
        ):
            tk.Button(
                act,
                text=txt,
                bg=BG_INPUT,
                fg=ACCENT_YELLOW if txt == "100局回测" else TEXT_PRIMARY,
                bd=0,
                padx=6,
                pady=3,
                font=("Microsoft YaHei UI", 8, "bold" if txt == "100局回测" else "normal"),
                command=cmd,
            ).pack(side=tk.LEFT, padx=(0, 3))

        self._refresh_ledger_view()

    def _build_autopilot_page(self, parent: tk.Frame) -> None:
        # Prominent RED high-risk warning banner
        warn_box = tk.Frame(
            parent,
            bg="#3B0A10",
            highlightbackground="#FF3B5C",
            highlightthickness=2,
            padx=10,
            pady=8,
        )
        warn_box.pack(fill=tk.X, pady=(0, 8))
        tk.Label(
            warn_box,
            text="⚠️ 红色高风险警告：实验性全自动挂机 / 一条龙模块",
            bg="#3B0A10",
            fg="#FF4D6D",
            font=("Microsoft YaHei UI", 9, "bold"),
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            warn_box,
            text=(
                "1. 真实点击模式会通过 Win32 SendInput 发送前台鼠标点击，可能违反游戏用户协议并触发风控/封号！\n"
                "2. 本模块默认锁定在安全的 Dry-Run 模拟演练模式；仅限技术研究，启用真实点击即代表风险完全自担。\n"
                "3. 内置四重保险：全局 F11 毫秒急停、人工移鼠标自动交权、45ms 出价熔断、非前台自动暂停。"
            ),
            bg="#3B0A10",
            fg="#FECDD3",
            font=("Microsoft YaHei UI", 8),
            justify="left",
            wraplength=400,
            anchor="w",
        ).pack(fill=tk.X, pady=(4, 0))

        ctrl_card = tk.Frame(parent, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=8, pady=8)
        ctrl_card.pack(fill=tk.X, pady=(0, 8))

        tk.Checkbutton(
            ctrl_card,
            text="我已阅读上方红色风险警告，自愿承担一切账号风控后果",
            variable=self.var_auto_risk_ok,
            bg=BG_CARD,
            fg="#FCA5A5",
            selectcolor="#3B0A10",
            activebackground=BG_CARD,
            activeforeground="#FF4D6D",
            font=("Microsoft YaHei UI", 8, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 6))

        mode_row = tk.Frame(ctrl_card, bg=BG_CARD)
        mode_row.pack(fill=tk.X, pady=(0, 6))
        tk.Radiobutton(
            mode_row,
            text="🟢 Dry-Run 演练（安全，不发真实点击）",
            value=AutopilotMode.DRY_RUN.value,
            variable=self.var_auto_mode,
            bg=BG_CARD,
            fg=STATUS_BUY,
            selectcolor=BG_INPUT,
            activebackground=BG_CARD,
            font=("Microsoft YaHei UI", 8, "bold"),
        ).pack(anchor="w")
        tk.Radiobutton(
            mode_row,
            text="🔴 真实一条龙托管（高风险，需勾选上方确认）",
            value=AutopilotMode.LIVE_AUTO.value,
            variable=self.var_auto_mode,
            bg=BG_CARD,
            fg="#FF4D6D",
            selectcolor="#3B0A10",
            activebackground=BG_CARD,
            font=("Microsoft YaHei UI", 8, "bold"),
        ).pack(anchor="w")

        prm = tk.Frame(ctrl_card, bg=BG_CARD)
        prm.pack(fill=tk.X, pady=(2, 8))
        self._make_inline_input(prm, "止损系数×B*", self.var_auto_margin, width=5)
        self._make_inline_input(prm, "单局弹药", self.var_auto_max_bids, width=4)
        self._make_inline_input(prm, "最多局数", self.var_auto_max_matches, width=4)

        btn_row = tk.Frame(ctrl_card, bg=BG_CARD)
        btn_row.pack(fill=tk.X)
        tk.Button(
            btn_row,
            text="▶ 启动一条龙 / 演练",
            bg=ACCENT_YELLOW,
            fg="#0D1015",
            bd=0,
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=12,
            pady=6,
            command=self._start_autopilot,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        tk.Button(
            btn_row,
            text="⛔ 紧急急停 (F11)",
            bg="#DC2626",
            fg="#FFFFFF",
            bd=0,
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=12,
            pady=6,
            command=self._emergency_stop_autopilot,
        ).pack(side=tk.RIGHT, fill=tk.X, expand=True)

        log_card = tk.Frame(parent, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=8, pady=6)
        log_card.pack(fill=tk.BOTH, expand=True)
        self.lbl_auto_stage = tk.Label(
            log_card,
            text="状态：IDLE（默认锁定） | 按钮坐标见 data/default_autopilot.json",
            bg=BG_CARD,
            fg=ACCENT_CYAN,
            font=("Microsoft YaHei UI", 8, "bold"),
            anchor="w",
        )
        self.lbl_auto_stage.pack(fill=tk.X, pady=(0, 4))

        self.txt_auto_log = tk.Text(
            log_card,
            bg="#0A0D12",
            fg="#CBD5E1",
            font=("Consolas", 8),
            bd=0,
            height=15,
            state=tk.DISABLED,
            wrap=tk.WORD,
        )
        self.txt_auto_log.pack(fill=tk.BOTH, expand=True)

    def _make_kpi_box(self, parent: tk.Frame, title: str, initial: str, color: str) -> tk.Label:
        box = tk.Frame(parent, bg="#10151E", padx=4, pady=4)
        box.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        tk.Label(box, text=title, bg="#10151E", fg=TEXT_MUTED, font=("Microsoft YaHei UI", 7)).pack()
        lbl = tk.Label(box, text=initial, bg="#10151E", fg=color, font=("Consolas", 11, "bold"))
        lbl.pack()
        return lbl

    def _make_inline_input(self, parent: tk.Frame, label: str, var: tk.StringVar, width: int) -> None:
        tk.Label(parent, text=label, bg=parent.cget("bg"), fg=TEXT_MUTED, font=("Microsoft YaHei UI", 8)).pack(
            side=tk.LEFT, padx=(0, 3)
        )
        entry = tk.Entry(
            parent,
            textvariable=var,
            width=width,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=ACCENT_YELLOW,
            bd=0,
            font=("Consolas", 9),
        )
        entry.pack(side=tk.LEFT, padx=(0, 7), ipady=2)
        entry.bind("<Return>", lambda _e: self._recalculate())

    def _setup_hotkeys(self) -> None:
        self.hotkeys = GlobalHotkeyManager()
        self.hotkeys.register(1, "toggle_visible", self.hotkey_cfg["toggle_visible"], lambda: self.root.after(0, self.toggle_visibility))
        self.hotkeys.register(2, "click_through", self.hotkey_cfg["click_through"], lambda: self.root.after(0, self.toggle_click_through))
        self.hotkeys.register(3, "capture_now", self.hotkey_cfg["capture_now"], lambda: self.root.after(0, self.capture_and_evaluate))
        self.hotkeys.register(4, "calibrate_roi", self.hotkey_cfg["calibrate_roi"], lambda: self.root.after(0, self.open_calibrator))
        self.hotkeys.register(5, "emergency_stop", self.hotkey_cfg["emergency_stop"], lambda: self.root.after(0, self._emergency_stop_autopilot))
        status = self.hotkeys.start()
        conflicts = [k for k, ok in status.items() if not ok]
        if conflicts:
            self.var_status.set(f"热键冲突({', '.join(conflicts)})，可在 config/hud_config.json 自定义")

    def _handle_tk_exception(self, exc_type, exc_val, exc_tb) -> None:
        log_path = self.root_dir / "user_data" / "crash.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        tb_text = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        with log_path.open("a", encoding="utf-8") as f:
            f.write(f"\n=== {datetime.now().isoformat(timespec='seconds')} ===\n{tb_text}")
        if hasattr(self, "var_status"):
            self.var_status.set(f"操作异常: {exc_val}（详情见 user_data/crash.log）")

    # --- Window / Mode Controls ---
    def _start_drag(self, event: tk.Event) -> None:
        self._drag_offset = (event.x, event.y)

    def _on_drag(self, event: tk.Event) -> None:
        x = self.root.winfo_x() + event.x - self._drag_offset[0]
        y = self.root.winfo_y() + event.y - self._drag_offset[1]
        self.root.geometry(f"+{x}+{y}")

    def _on_alpha_change(self, _val: str) -> None:
        self.root.attributes("-alpha", float(self.var_alpha.get()))

    def _switch_tab(self, name: str) -> None:
        for pg in (self.page_hud, self.page_ledger, self.page_auto):
            pg.pack_forget()
        self.btn_tab_hud.configure(bg=BG_INPUT, fg=TEXT_PRIMARY, font=("Microsoft YaHei UI", 9))
        self.btn_tab_ledger.configure(bg=BG_INPUT, fg=TEXT_PRIMARY, font=("Microsoft YaHei UI", 9))
        self.btn_tab_auto.configure(bg="#361217", fg="#FCA5A5", font=("Microsoft YaHei UI", 9, "bold"))

        if name == "hud":
            self.page_hud.pack(fill=tk.BOTH, expand=True)
            self.btn_tab_hud.configure(bg=ACCENT_YELLOW, fg="#0D1015", font=("Microsoft YaHei UI", 9, "bold"))
        elif name == "ledger":
            self.page_ledger.pack(fill=tk.BOTH, expand=True)
            self.btn_tab_ledger.configure(bg=ACCENT_YELLOW, fg="#0D1015", font=("Microsoft YaHei UI", 9, "bold"))
            self._refresh_ledger_view()
        else:
            self.page_auto.pack(fill=tk.BOTH, expand=True)
            self.btn_tab_auto.configure(bg="#DC2626", fg="#FFFFFF", font=("Microsoft YaHei UI", 9, "bold"))

    def toggle_visibility(self) -> None:
        self.hidden_mode = not self.hidden_mode
        if self.hidden_mode:
            self.root.withdraw()
        else:
            self.root.deiconify()
            self.root.attributes("-topmost", True)

    def toggle_anti_capture(self) -> None:
        self.anti_capture = not self.anti_capture
        ok = set_exclude_from_capture(self.root, self.anti_capture)
        if self.anti_capture and ok:
            self.btn_anti_cap.configure(bg="#143528", fg=STATUS_BUY, text="隐身")
            self.var_status.set("已开启防截屏/防录屏隐身（HUD 盖在棋盘上也不影响 F9 识图）")
        else:
            self.anti_capture = False
            self.btn_anti_cap.configure(bg=BG_INPUT, fg=TEXT_MUTED, text="可见")
            self.var_status.set("已关闭防录屏隐身（HUD 可被截屏/录屏拍到）")

    def toggle_web_mirror(self) -> None:
        if self.web_mirror.running:
            self.web_mirror.stop()
            self.btn_web.configure(bg=BG_INPUT, fg=TEXT_MUTED, text="副屏")
            self.var_status.set("已关闭手机/副屏局域网网页控制台")
        else:
            try:
                url = self.web_mirror.start()
                self.btn_web.configure(bg="#1E3A5F", fg=ACCENT_CYAN, text="副屏:开")
                self.var_status.set(f"手机/副屏浏览器打开：{url}")
            except Exception as exc:
                self.var_status.set(f"副屏服务启动失败: {exc}")

    def toggle_click_through(self) -> None:
        self.click_through = not self.click_through
        ok = set_click_through(self.root, self.click_through)
        hk = self.hotkey_cfg["click_through"].upper()
        if self.click_through and ok:
            self.lbl_title.configure(text=f"⚡ ZZZ HUD [穿透中 - 按{hk}恢复]", fg=ACCENT_CYAN)
            self.btn_through.configure(bg=ACCENT_CYAN, fg="#05070B")
            self.var_status.set(f"鼠标穿透已开启（不挡游戏点击，按 {hk} 恢复交互）")
        else:
            self.click_through = False
            self.lbl_title.configure(text="⚡ ZZZ 拍卖大亨 HUD v0.2", fg=ACCENT_YELLOW)
            self.btn_through.configure(bg=BG_INPUT, fg=ACCENT_CYAN)
            self.var_status.set(f"交互模式已恢复 | {hk}穿透 F9识图 F10校准")

    def toggle_compact_mode(self) -> None:
        self.compact_mode = not self.compact_mode
        if self.compact_mode:
            self.body.pack_forget()
            self.mini_bar.pack(fill=tk.X)
            self.btn_compact.configure(text="展开")
            self.root.geometry(f"450x68+{self.root.winfo_x()}+{self.root.winfo_y()}")
        else:
            self.mini_bar.pack_forget()
            self.body.pack(fill=tk.BOTH, expand=True)
            self.btn_compact.configure(text="迷你")
            self.root.geometry(f"450x780+{self.root.winfo_x()}+{self.root.winfo_y()}")

    def toggle_ocr(self) -> None:
        self.ocr_enabled = not self.ocr_enabled
        if self.ocr_enabled:
            self.btn_ocr.configure(text="OCR:开", bg="#1E3A5F", fg=ACCENT_CYAN)
            self.var_status.set("已开启 OCR 自动读文字（后台异步运行，首次加载模型约需 2~4 秒）")
        else:
            self.btn_ocr.configure(text="OCR:关", bg=BG_INPUT, fg=TEXT_MUTED)
            self.var_status.set("已关闭 OCR（纯视觉识盘极速模式 < 25ms，可手动填区间/线索）")

    def toggle_auto_poll(self) -> None:
        self.auto_poll = not self.auto_poll
        if self.auto_poll:
            self.btn_auto.configure(text="自动:开", bg=STATUS_BUY, fg="#05070B")
            self._schedule_poll()
        else:
            self.btn_auto.configure(text="自动:关", bg=BG_INPUT, fg=TEXT_MUTED)
            if self._poll_job is not None:
                self.root.after_cancel(self._poll_job)
                self._poll_job = None

    def _schedule_poll(self) -> None:
        if not self.auto_poll:
            return
        self.capture_and_evaluate()
        self._poll_job = self.root.after(1600, self._schedule_poll)

    def _on_character_change(self) -> None:
        self._update_character_tip()
        self._recalculate()

    def _update_character_tip(self) -> None:
        prof = CHARACTER_PROFILES.get(self.var_character.get(), CHARACTER_PROFILES["未指定"])
        threat = " ⚠高抢拍威胁" if prof.early_snipe_threat else ""
        self.lbl_char_tip.configure(text=f"角色[{prof.name}] {prof.trait}{threat}：{prof.hint}")

    # --- Capture, Calibration, Demo, Board Editing ---
    def open_calibrator(self) -> None:
        try:
            if self.click_through:
                self.toggle_click_through()
            rect, found = self.capturer.target_rect()
            self.var_status.set(
                f"校准目标：{'绝区零窗口' if found else '主屏幕'} ({rect.width}x{rect.height})"
            )
            RoiCalibratorOverlay(
                self.root,
                target_rect=rect,
                roi=self.roi,
                on_done=lambda saved: self.var_status.set(
                    "ROI 坐标已保存到 config/roi_profile.json" if saved else "已取消校准"
                ),
            )
        except Exception as exc:
            self.var_status.set(f"打开校准器失败: {exc}")

    def capture_and_evaluate(self) -> None:
        """Run screen capture, OpenCV parsing, and optional OCR on a background thread (0ms UI block)."""
        if self._capture_busy:
            return
        self._capture_busy = True
        use_ocr = self.ocr_enabled and self.ocr.available

        def _worker() -> None:
            try:
                crops, rect, found_game = self.capturer.capture_named_regions()
                parsed = self.parser.parse_image(crops["board"], use_cache=True)
                ocr_constraints = None
                ocr_bid = None
                warns: List[str] = []
                if use_ocr:
                    ocr_constraints, ocr_bid = self.ocr.read_constraints(
                        ref_crop=crops.get("reference_range"),
                        clues_crop=crops.get("clues"),
                        bid_crop=crops.get("current_bid"),
                    )
                    warns = validate_constraints_consistency(
                        ocr_constraints, detected_blocks=len(parsed.blocks)
                    )
                self.root.after(
                    0,
                    lambda: self._apply_capture_result(
                        crops["board"], parsed, rect, found_game, ocr_constraints, ocr_bid, warns
                    ),
                )
            except Exception as exc:
                err_msg = str(exc)
                self.root.after(0, lambda: self._on_capture_error(err_msg))

        threading.Thread(target=_worker, name="zzz-capture-worker", daemon=True).start()

    def _on_capture_error(self, err_msg: str) -> None:
        self._capture_busy = False
        self.var_status.set(f"识图失败: {err_msg}")

    def _apply_capture_result(
        self,
        board_bgr,
        parsed: BoardParseResult,
        rect,
        found_game: bool,
        ocr_constraints,
        ocr_bid,
        warns: List[str],
    ) -> None:
        self._capture_busy = False
        try:
            self._last_board_bgr = board_bgr
            self._last_parsed = parsed
            self.grid = parsed.grid
            self.blocks = parsed.blocks

            ocr_msg = ""
            if ocr_constraints is not None:
                if ocr_constraints.ref_min is not None and ocr_constraints.ref_max is not None:
                    self.var_ref_range.set(
                        f"{fmt_coin(ocr_constraints.ref_min)}~{fmt_coin(ocr_constraints.ref_max)}"
                    )
                if ocr_bid is not None and ocr_bid > 0:
                    self.var_bid.set(str(int(ocr_bid)))
                if ocr_constraints.raw_texts:
                    ocr_msg = f" | OCR {len(ocr_constraints.raw_texts)}条"
                if warns:
                    ocr_msg += f" (闸门拦截:{warns[0]})"

            self._recalculate()
            src = f"游戏窗口({rect.width}x{rect.height})" if found_game else f"全屏({rect.width}x{rect.height})"
            self.var_status.set(f"已识图 [{src}] 检出 {len(self.blocks)} 块{ocr_msg}")
        except Exception as exc:
            self.var_status.set(f"应用识图结果失败: {exc}")

    def load_image_file(self) -> None:
        path_str = filedialog.askopenfilename(
            title="选择游戏截图或棋盘裁剪图",
            filetypes=[("Image Files", "*.png;*.jpg;*.jpeg;*.bmp;*.webp")],
        )
        if not path_str:
            return
        try:
            img = imread_unicode(Path(path_str))
            h, w = img.shape[:2]
            if w > 900 and h > 500:
                rx, ry, rw, rh = self.roi.get_region("board")
                board_img = img[int(ry * h) : int((ry + rh) * h), int(rx * w) : int((rx + rw) * w)]
            else:
                board_img = img
            parsed = self.parser.parse_image(board_img)
            self._last_board_bgr = board_img
            self._last_parsed = parsed
            self.grid = parsed.grid
            self.blocks = parsed.blocks
            self._recalculate()
            self.var_status.set(f"已从图片识别 {len(self.blocks)} 块 ({Path(path_str).name})")
        except Exception as exc:
            messagebox.showerror("读取失败", str(exc))

    def load_demo_board(self) -> None:
        demo_blocks, venue, bid, clue_cost, ref_str, clue_str, char_name = build_demo_scenario()
        synth_img = render_synthetic_board(demo_blocks, cols=self.cols, rows=self.rows, cell_px=48)
        parsed = self.parser.parse_image(synth_img)
        self._last_board_bgr = synth_img
        self._last_parsed = parsed
        self.grid = parsed.grid
        self.blocks = parsed.blocks
        self.var_venue.set(venue.value)
        self.var_character.set(char_name)
        self._update_character_tip()
        self.var_bid.set(str(int(bid)))
        self.var_clue_cost.set(str(int(clue_cost)))
        self.var_ref_range.set(ref_str)
        self.var_clue_text.set(clue_str)
        self._recalculate()
        self.var_status.set(
            f"341图鉴演练局已加载：识别出 {len(self.blocks)} 块（含 3×4 结构铁律 Z/S 锁定）"
        )

    def save_debug_capture(self) -> None:
        if self._last_board_bgr is None or self._last_parsed is None:
            self.var_status.set("暂无可保存的识图结果，请先按 F9 识图或加载演练局")
            return
        import cv2

        debug_dir = self.root_dir / "debug_captures"
        debug_dir.mkdir(parents=True, exist_ok=True)
        vis = draw_debug_overlay(self._last_board_bgr, self._last_parsed, self.cols, self.rows)
        out_path = debug_dir / f"board_debug_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        ok, buf = cv2.imencode(".png", vis)
        if ok:
            buf.tofile(str(out_path))
            self.var_status.set(f"已保存识图调试叠加图：{out_path.name}")
        else:
            self.var_status.set("保存调试图失败")

    def clear_board(self) -> None:
        self.grid = [[Rarity.EMPTY for _ in range(self.cols)] for _ in range(self.rows)]
        self.blocks = []
        self._recalculate()
        self.var_status.set("盘面已清空")

    def _on_board_left_click(self, event: tk.Event) -> None:
        c = event.x // self.cell_px
        r = event.y // self.cell_px
        if not (0 <= r < self.rows and 0 <= c < self.cols):
            return
        cur = self.grid[r][c]
        idx = CLICK_CYCLE.index(cur) if cur in CLICK_CYCLE else 0
        self.grid[r][c] = CLICK_CYCLE[(idx + 1) % len(CLICK_CYCLE)]
        self.blocks = BoardParser.blocks_from_grid(self.grid)
        self._recalculate()

    def _on_board_right_click(self, event: tk.Event) -> None:
        c = event.x // self.cell_px
        r = event.y // self.cell_px
        if not (0 <= r < self.rows and 0 <= c < self.cols):
            return
        self.grid[r][c] = Rarity.EMPTY
        self.blocks = BoardParser.blocks_from_grid(self.grid)
        self._recalculate()

    def _redraw_board_canvas(self) -> None:
        cv = self.board_canvas
        px = self.cell_px
        risk_ids = {rf.block_id for rf in (self.last_result.risk_flags if self.last_result else [])}
        ev_map = self.last_result.block_expected_values if self.last_result else {}

        # Initialize 120 cell rectangles once, then update fill in-place for zero flicker
        if not self._cell_rect_ids:
            self._cell_rect_ids = []
            for r in range(self.rows):
                row_ids: List[int] = []
                for c in range(self.cols):
                    x1, y1 = c * px + 1, r * px + 1
                    x2, y2 = x1 + px - 2, y1 + px - 2
                    rid = cv.create_rectangle(x1, y1, x2, y2, fill=RARITY_COLORS[Rarity.EMPTY], outline="#10151E", width=1)
                    row_ids.append(rid)
                self._cell_rect_ids.append(row_ids)

        for r in range(self.rows):
            for c in range(self.cols):
                cv.itemconfigure(self._cell_rect_ids[r][c], fill=RARITY_COLORS[self.grid[r][c]])

        for oid in self._overlay_ids:
            cv.delete(oid)
        self._overlay_ids.clear()

        for blk in self.blocks:
            x1 = blk.col * px + 1
            y1 = blk.row * px + 1
            x2 = (blk.col + blk.width) * px - 1
            y2 = (blk.row + blk.height) * px - 1
            is_risk = blk.block_id in risk_ids
            self._overlay_ids.append(
                cv.create_rectangle(x1, y1, x2, y2, outline="#FF2E54" if is_risk else "#0D1015", width=2 if is_risk else 1)
            )

            tag = "?" if blk.rarity == Rarity.UNKNOWN else blk.rarity.value
            ev_tuple = ev_map.get(blk.block_id)
            if ev_tuple is not None and (blk.width >= 2 or blk.height >= 2):
                ev_w = ev_tuple[0] / 10000.0
                txt = f"{tag}\n{ev_w:.0f}w" if ev_w >= 1 else f"{tag}"
            else:
                txt = tag
            self._overlay_ids.append(
                cv.create_text(
                    (x1 + x2) / 2,
                    (y1 + y2) / 2,
                    text=txt,
                    fill="#0D1015" if blk.rarity in (Rarity.S, Rarity.C, Rarity.UNKNOWN) else "#FFFFFF",
                    font=("Consolas", 7, "bold"),
                    justify="center",
                )
            )

        counts: Dict[Rarity, int] = {}
        for b in self.blocks:
            counts[b.rarity] = counts.get(b.rarity, 0) + 1
        parts = [f"{r.value}:{counts[r]}" for r in (Rarity.Z, Rarity.S, Rarity.A, Rarity.B, Rarity.C, Rarity.UNKNOWN) if counts.get(r)]
        self.lbl_block_summary.configure(text=f"{len(self.blocks)}块 " + " ".join(parts))

    # --- Valuation ---
    def _build_constraints_from_ui(self) -> Tuple[ClueConstraints, List[str]]:
        lines: List[str] = []
        ref_txt = self.var_ref_range.get().strip()
        if ref_txt:
            rng = parse_price_range(ref_txt)
            if rng is not None:
                lines.append(f"参考估值 {rng[0]}~{rng[1]}")
        clue_txt = self.var_clue_text.get().strip()
        if clue_txt:
            for seg in clue_txt.replace("；", ";").replace("，", ",").split(","):
                for sub in seg.split(";"):
                    if sub.strip():
                        lines.append(sub.strip())
        c = parse_clue_lines(lines)
        prof = CHARACTER_PROFILES.get(self.var_character.get())
        if prof and prof.exclude_categories:
            for cat in prof.exclude_categories:
                if cat not in c.excluded_categories:
                    c.excluded_categories.append(cat)
        warns = validate_constraints_consistency(c, detected_blocks=len(self.blocks))
        return c, warns

    def _recalculate(self) -> None:
        venue = Venue(self.var_venue.get())
        bid = parse_single_price(self.var_bid.get()) or 0.0
        clue_cost = parse_single_price(self.var_clue_cost.get()) or 0.0
        constraints, gate_warns = self._build_constraints_from_ui()

        res = self.engine.evaluate(
            blocks=self.blocks,
            venue=venue,
            constraints=constraints,
            current_bid=bid,
            clue_cost=clue_cost,
            num_samples=4000,
        )
        if gate_warns:
            res.notes.extend(gate_warns)
        self.last_result = res

        self.lbl_bstar.configure(text=fmt_coin(res.optimal_bid_cap))
        self.lbl_p25.configure(text=fmt_coin(res.p25))
        self.lbl_p50.configure(text=fmt_coin(res.p50))
        self.lbl_jackpot.configure(text=f"{res.jackpot_4m_prob*100:.0f}%/{res.assassin_z_prob*100:.0f}%")
        self.lbl_range_stats.configure(
            text=f"P10~P90: {fmt_coin(res.p10)} ~ {fmt_coin(res.p90)} | 均值: {fmt_coin(res.mean)} | 样本: {res.accepted_samples}"
        )
        self.lbl_bid_plan.configure(text=res.bid_button_plan)
        self.lbl_early_snipe.configure(text=res.early_snipe_advice)

        prob_color = STATUS_BUY if res.profit_prob >= 0.65 else (STATUS_CAUTION if res.profit_prob >= 0.45 else STATUS_PASS)
        self.lbl_profit_prob.configure(text=f"盈利概率: {res.profit_prob * 100:.1f}%", fg=prob_color)

        ev_color = STATUS_BUY if res.expected_net_profit >= 0 else STATUS_PASS
        ev_sign = "+" if res.expected_net_profit > 0 else ""
        self.lbl_ev.configure(
            text=f"期望净收: {ev_sign}{fmt_coin(res.expected_net_profit)} | CVaR10 {fmt_coin(res.cvar_10_net)}",
            fg=ev_color,
        )

        rec_bg = {"BUY": "#11301E", "CAUTION": "#33250B", "PASS": "#361217"}.get(res.recommendation_level, BG_INPUT)
        rec_fg = {"BUY": STATUS_BUY, "CAUTION": STATUS_CAUTION, "PASS": STATUS_PASS}.get(res.recommendation_level, TEXT_PRIMARY)
        extra_note = f"\n※ {'; '.join(res.notes)}" if res.notes else ""
        self.lbl_recommend.configure(text=res.recommendation + extra_note, bg=rec_bg, fg=rec_fg)

        if res.risk_flags:
            reasons = "；".join(f.reason for f in res.risk_flags[:2])
            self.lbl_risk.configure(text=f"⚠ 风险雷达({len(res.risk_flags)})：{reasons}", fg="#FB7185")
        else:
            self.lbl_risk.configure(text="风险雷达：当前盘面未发现高方差雷区", fg=TEXT_MUTED)

        self.lbl_mini.configure(
            text=f"B* {fmt_coin(res.optimal_bid_cap)} | P50 {fmt_coin(res.p50)} | 胜率 {res.profit_prob*100:.0f}% | EV {ev_sign}{fmt_coin(res.expected_net_profit)}",
            fg=rec_fg,
        )
        self._redraw_board_canvas()
        self._update_mirror_snapshot()

    def _update_mirror_snapshot(self) -> None:
        """Build a thread-safe plain-dict snapshot on the Tk main thread for LAN Web Mirror."""
        res = self.last_result
        venue = Venue(self.var_venue.get())
        ev_map = res.block_expected_values if res else {}
        self._mirror_snapshot = {
            "venue": venue.value,
            "venue_label": VENUE_LABELS[venue],
            "character": self.var_character.get(),
            "optimal_bid_cap": res.optimal_bid_cap if res else 0.0,
            "p10": res.p10 if res else 0.0,
            "p25": res.p25 if res else 0.0,
            "p50": res.p50 if res else 0.0,
            "p90": res.p90 if res else 0.0,
            "jackpot_4m_prob": res.jackpot_4m_prob if res else 0.0,
            "assassin_z_prob": res.assassin_z_prob if res else 0.0,
            "profit_prob": res.profit_prob if res else 0.0,
            "expected_net_profit": res.expected_net_profit if res else 0.0,
            "accepted_samples": res.accepted_samples if res else 0,
            "bid_button_plan": res.bid_button_plan if res else "",
            "early_snipe_advice": res.early_snipe_advice if res else "",
            "recommendation": res.recommendation if res else "",
            "recommendation_level": res.recommendation_level if res else "CAUTION",
            "autopilot_status": {
                "running": self.autopilot.status.running,
                "mode": self.autopilot.status.mode,
                "stage": self.autopilot.status.stage,
                "last_action": self.autopilot.status.last_action,
            },
            "grid": [[cell.value for cell in row] for row in self.grid],
            "blocks": [
                {
                    "id": b.block_id,
                    "row": b.row,
                    "col": b.col,
                    "width": b.width,
                    "height": b.height,
                    "rarity": b.rarity.value,
                    "ev": ev_map[b.block_id][0] if b.block_id in ev_map else None,
                }
                for b in self.blocks
            ],
            "ledger_summary": asdict(self.ledger.summarize()),
        }

    def _export_mirror_state(self) -> Dict[str, Any]:
        return dict(self._mirror_snapshot)

    # --- Ledger, Calibration & Strategy Backtest ---
    def _run_backtest_popup(self) -> None:
        venue = Venue(self.var_venue.get())
        self.var_status.set(f"正在运行 {VENUE_LABELS[venue]} 100 局策略回测...")
        self.root.update_idletasks()
        report = self.engine.run_strategy_backtest(venue=venue, rounds=100)
        lines = [f"【{VENUE_LABELS[venue]} · 341全图鉴 100局四人博弈回测】\n"]
        for name, st in report.strategies.items():
            lines.append(
                f"• {name}\n"
                f"  累计净利: {'+' if st['net'] >= 0 else ''}{fmt_coin(st['net'])} | "
                f"场均: {'+' if st['avg_net'] >= 0 else ''}{fmt_coin(st['avg_net'])} | "
                f"得标率: {st['win_rate']*100:.0f}% | 吃返还次数: {int(st['rebates'])}"
            )
        self.var_status.set("100 局策略回测完成")
        messagebox.showinfo("100 局策略回测结果", "\n".join(lines))

    def _record_ledger_entry(self) -> None:
        venue = self.var_venue.get()
        outcome = self.var_led_outcome.get()
        bid = parse_single_price(self.var_bid.get()) or 0.0
        clue_cost = parse_single_price(self.var_clue_cost.get()) or 0.0
        actual = parse_single_price(self.var_led_actual.get()) or 0.0
        rebate = parse_single_price(self.var_led_rebate.get()) or 0.0
        p50 = self.last_result.p50 if self.last_result and self.last_result.block_count > 0 else None

        rec = self.ledger.add_match(
            venue=venue,
            outcome=outcome,
            clue_cost=clue_cost,
            bid_price=bid,
            actual_value=actual,
            rebate_received=rebate,
            character=self.var_character.get(),
            predicted_p50=p50,
            notes=self.var_led_note.get(),
        )
        self.var_led_note.set("")
        self._refresh_ledger_view()
        self.var_status.set(f"已记账 #{rec.id}：净盈亏 {'+' if rec.net_profit > 0 else ''}{fmt_coin(rec.net_profit)}")

    def _record_calibration_sample(self) -> None:
        try:
            rarity = Rarity(self.var_cal_rarity.get().strip().upper())
            area = max(1, int(self.var_cal_area.get().strip()))
            price = parse_single_price(self.var_cal_price.get())
            if price is None or price <= 0:
                raise ValueError("请输入有效实价")
            venue = Venue(self.var_venue.get())
            self.catalog.record_observation(venue=venue, rarity=rarity, area=area, observed_price=price)
            self.lbl_cal_info.configure(
                text=f"先验自校准（341图鉴基线 + 已学习 {self.catalog.observation_count()} 条单品样本）"
            )
            self.var_cal_price.set("")
            self._recalculate()
            self.var_status.set(f"已写入校准样本：{VENUE_LABELS[venue]} {rarity.value}级({area}格) = {fmt_coin(price)}")
        except Exception as exc:
            messagebox.showwarning("校准输入有误", str(exc))

    def _refresh_ledger_view(self) -> None:
        summary = self.ledger.summarize()
        sign = "+" if summary.total_net_profit > 0 else ""
        self.lbl_led_summary.configure(
            text=(
                f"累计净收益: {sign}{fmt_coin(summary.total_net_profit)} | "
                f"对局: {summary.total_matches} | 盈利局: {summary.profitable_rate*100:.0f}% | "
                f"场均: {fmt_coin(summary.avg_net_profit)}"
            ),
            fg=STATUS_BUY if summary.total_net_profit >= 0 else STATUS_PASS,
        )

        if summary.by_venue:
            parts = []
            for vk, st in summary.by_venue.items():
                v_lbl = VENUE_LABELS.get(Venue(vk), vk) if vk in ("public", "nouveau", "tycoon") else vk
                parts.append(f"{v_lbl}({int(st['matches'])}局 均{fmt_coin(st['avg_profit'])})")
            self.lbl_led_breakdown.configure(text="分场次：" + "  |  ".join(parts))
        else:
            self.lbl_led_breakdown.configure(text="分场次：暂无记录")

        for item in self.tree.get_children():
            self.tree.delete(item)
        recent = self.ledger.list_matches(limit=60)
        self._draw_profit_chart(list(reversed(recent[:18])))
        outcome_map = {"WON": "中标", "PASS_REBATE": "吃返还", "PASS_ZERO": "停手"}
        for rec in recent:
            v_lbl = VENUE_LABELS.get(Venue(rec.venue), rec.venue) if rec.venue in ("public", "nouveau", "tycoon") else rec.venue
            val_col = rec.actual_value if rec.outcome == "WON" else rec.rebate_received
            self.tree.insert(
                "",
                tk.END,
                values=(
                    rec.id,
                    v_lbl,
                    outcome_map.get(rec.outcome, rec.outcome),
                    fmt_coin(rec.bid_price),
                    fmt_coin(val_col),
                    f"{'+' if rec.net_profit > 0 else ''}{fmt_coin(rec.net_profit)}",
                ),
            )
        if self.last_result is not None:
            self._update_mirror_snapshot()

    def _draw_profit_chart(self, records) -> None:
        cv = self.profit_chart
        cv.delete("all")
        w = max(360, int(cv.winfo_width() or 395))
        h = 48
        mid_y = h // 2
        cv.create_line(4, mid_y, w - 4, mid_y, fill="#263042", width=1)
        if not records:
            cv.create_text(w // 2, mid_y, text="记录对局后显示近 18 局盈亏趋势柱状图", fill=TEXT_MUTED, font=("Microsoft YaHei UI", 8))
            return
        max_abs = max(max(abs(r.net_profit) for r in records), 1.0)
        n = len(records)
        slot_w = (w - 16) / max(1, n)
        bar_w = max(4.0, min(16.0, slot_w * 0.68))
        for i, rec in enumerate(records):
            cx = 8 + (i + 0.5) * slot_w
            bh = (abs(rec.net_profit) / max_abs) * (mid_y - 5)
            color = STATUS_BUY if rec.net_profit >= 0 else STATUS_PASS
            y1, y2 = (mid_y - max(2.0, bh), mid_y) if rec.net_profit >= 0 else (mid_y, mid_y + max(2.0, bh))
            cv.create_rectangle(cx - bar_w / 2, y1, cx + bar_w / 2, y2, fill=color, outline="")

    def _delete_selected_match(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        vals = self.tree.item(sel[0], "values")
        if vals:
            self.ledger.delete_match(int(vals[0]))
            self._refresh_ledger_view()

    def _export_csv(self) -> None:
        out = filedialog.asksaveasfilename(
            title="导出账本 CSV",
            defaultextension=".csv",
            initialfile="zzz_auction_ledger.csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not out:
            return
        cnt = self.ledger.export_csv(Path(out))
        self.var_status.set(f"已导出 {cnt} 条记录到 {Path(out).name}")

    def _export_json(self) -> None:
        out = filedialog.asksaveasfilename(
            title="导出账本 JSON",
            defaultextension=".json",
            initialfile="zzz_auction_ledger.json",
            filetypes=[("JSON", "*.json")],
        )
        if not out:
            return
        cnt = self.ledger.export_json(Path(out))
        self.var_status.set(f"已导出 {cnt} 条记录到 {Path(out).name}")

    def _import_catalog(self) -> None:
        fp = filedialog.askopenfilename(
            title="导入外部藏品图鉴 (JSON / CSV)",
            filetypes=[("Catalog Files", "*.json;*.csv")],
        )
        if not fp:
            return
        try:
            count = self.catalog.import_external(Path(fp), replace=True)
            self._recalculate()
            self.var_status.set(f"成功导入 {count} 条外部图鉴记录并已重算")
        except Exception as exc:
            messagebox.showerror("导入失败", str(exc))

    def _save_replay_snapshot(self) -> None:
        constraints, _ = self._build_constraints_from_ui()
        actual = parse_single_price(self.var_led_actual.get()) or None
        fp = self.replays.save_replay(
            venue=Venue(self.var_venue.get()),
            character=self.var_character.get(),
            grid=self.grid,
            blocks=self.blocks,
            constraints=constraints,
            result=self.last_result,
            actual_value=actual,
            outcome=self.var_led_outcome.get(),
        )
        self.var_status.set(f"已保存复盘快照：{fp.name}")

    def _run_prior_calibration_popup(self) -> None:
        venue = Venue(self.var_venue.get())
        samples = self.replays.collect_tile_counts_for_venue(venue)
        report = calibrate_tier_priors(self.catalog, venue, samples, n_bootstrap=1000)
        lines = [f"【{VENUE_LABELS[venue]} · 面积换算实战先验反推（Bootstrap 90% CI）】", report.reliability_label, ""]
        for row in report.rows:
            lines.append(
                f"{row.rarity.value}级 | 当前:{row.prior_item_share*100:4.1f}% → 校准:{row.calibrated_item_share*100:4.1f}% "
                f"[{row.ci90_low*100:4.1f}~{row.ci90_high*100:4.1f}%] | 格数偏差:{row.tile_bias_pct:+4.1f}%"
            )
        if not report.rows:
            lines.append("请先在几局结算后点「存复盘」积累棋盘样本，即可自动反推真实掉落概率。")
        messagebox.showinfo("实战先验校准器", "\n".join(lines))

    def _start_autopilot(self) -> None:
        try:
            self.autopilot.config.b_star_margin_ratio = max(0.5, min(1.15, float(self.var_auto_margin.get())))
            self.autopilot.config.max_bids_per_match = max(1, min(10, int(self.var_auto_max_bids.get())))
            self.autopilot.config.max_matches_per_session = max(1, min(200, int(self.var_auto_max_matches.get())))
            mode = AutopilotMode(self.var_auto_mode.get())
            if mode == AutopilotMode.LIVE_AUTO:
                if not self.var_auto_risk_ok.get():
                    messagebox.showwarning("未确认风险", "请先勾选红色高风险免责确认框，再启用真实一条龙模式！")
                    return
                confirm = messagebox.askyesno(
                    "⚠️ 最后确认：启用高风险真实点击",
                    "即将启动【真实一条龙托管模式】，脚本会在游戏窗口前台发送鼠标点击。\n\n"
                    "• 随时按 F11 或大幅移动鼠标可立即急停\n"
                    "• 请确认已知晓账号风控风险并自行承担后果\n\n确定要启动吗？",
                )
                if not confirm:
                    return
            self.autopilot.start(mode=mode, risk_acknowledged=bool(self.var_auto_risk_ok.get()))
            self.lbl_auto_stage.configure(
                text=f"状态：运行中 [{mode.value}] | 按 F11 随时急停",
                fg="#FF4D6D" if mode == AutopilotMode.LIVE_AUTO else STATUS_BUY,
            )
            self._update_mirror_snapshot()
        except Exception as exc:
            messagebox.showerror("启动失败", str(exc))

    def _emergency_stop_autopilot(self) -> None:
        self.autopilot.emergency_stop("触发急停(F11)")
        if hasattr(self, "lbl_auto_stage"):
            self.lbl_auto_stage.configure(text="状态：⛔ 已急停 (F11)", fg="#FF4D6D")
        self.var_status.set("⛔ 一条龙已急停（F11）")
        if self.last_result is not None:
            self._update_mirror_snapshot()

    def _on_autopilot_log(self, line: str) -> None:
        def _append() -> None:
            if not hasattr(self, "txt_auto_log"):
                return
            self.txt_auto_log.configure(state=tk.NORMAL)
            self.txt_auto_log.insert(tk.END, line + "\n")
            self.txt_auto_log.see(tk.END)
            self.txt_auto_log.configure(state=tk.DISABLED)
            self.lbl_auto_stage.configure(
                text=f"状态：{self.autopilot.status.stage} [{self.autopilot.status.mode}] | 弹药:{self.autopilot.status.bids_this_match}/{self.autopilot.config.max_bids_per_match}"
            )
            if self.last_result is not None:
                self._update_mirror_snapshot()

        try:
            self.root.after(0, _append)
        except Exception:
            pass

    def _on_close(self) -> None:
        self.auto_poll = False
        self.autopilot.emergency_stop("HUD窗口关闭")
        self.web_mirror.stop()
        self.hotkeys.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.mainloop()
