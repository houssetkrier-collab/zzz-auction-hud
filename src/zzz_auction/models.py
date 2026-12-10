"""Core data models for ZZZ Auction HUD v0.2."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple


class Rarity(str, Enum):
    EMPTY = "EMPTY"
    UNKNOWN = "UNKNOWN"
    C = "C"
    B = "B"
    A = "A"
    S = "S"
    Z = "Z"

    @classmethod
    def item_rarities(cls) -> Tuple["Rarity", ...]:
        return (cls.C, cls.B, cls.A, cls.S, cls.Z)


RARITY_ORDER: Dict[Rarity, int] = {
    Rarity.C: 0,
    Rarity.B: 1,
    Rarity.A: 2,
    Rarity.S: 3,
    Rarity.Z: 4,
}

RARITY_COLORS: Dict[Rarity, str] = {
    Rarity.EMPTY: "#1A1F29",
    Rarity.UNKNOWN: "#CBD5E1",
    Rarity.C: "#4ADE80",
    Rarity.B: "#38BDF8",
    Rarity.A: "#C084FC",
    Rarity.S: "#FACC15",
    Rarity.Z: "#FF4D6D",
}

RARITY_LABELS: Dict[Rarity, str] = {
    Rarity.EMPTY: "空",
    Rarity.UNKNOWN: "未揭露",
    Rarity.C: "绿 C",
    Rarity.B: "蓝 B",
    Rarity.A: "紫 A",
    Rarity.S: "金 S",
    Rarity.Z: "红 Z",
}


class Venue(str, Enum):
    PUBLIC = "public"
    NOUVEAU = "nouveau"
    TYCOON = "tycoon"


VENUE_LABELS: Dict[Venue, str] = {
    Venue.PUBLIC: "大众场",
    Venue.NOUVEAU: "新贵场",
    Venue.TYCOON: "富豪场",
}


@dataclass(frozen=True)
class CharacterProfile:
    name: str
    trait: str
    hint: str
    exclude_categories: Tuple[str, ...] = ()
    early_snipe_threat: bool = False


CHARACTER_PROFILES: Dict[str, CharacterProfile] = {
    "未指定": CharacterProfile("未指定", "通用模式", "未应用特定角色先验"),
    "卡芙卡": CharacterProfile("卡芙卡", "R1 锁定 Z 级总数", "开局先填入 Z=N，精准排除无Z低价值局"),
    "叶瞬光": CharacterProfile("叶瞬光", "R1~R3 品类逐轮排空", "可在排除品类栏勾选已排空品类大幅收窄区间"),
    "星见雅": CharacterProfile("星见雅", "R1~R3 排空 C/B/A", "前3轮快速筛掉低品质，剩余未知块高概率为S/Z"),
    "挽昼": CharacterProfile("挽昼", "高星线索(4★+)", "优先买高星「单格均价」与「总价」神级线索"),
    "蕾米埃尔": CharacterProfile("蕾米埃尔", "R4 品质全显", "R4盘面品质全明，切记结合20w Z刺客防被顶高"),
    "薇薇安": CharacterProfile("薇薇安", "R2/R3 线索窃取", "偷到对手高价值线索后立刻录入实现信息差碾压"),
    "南宫羽": CharacterProfile("南宫羽", "R1 灰框限 {3,5}", "结合灰框占格特征快速推算大件位置"),
    "佩洛伊斯": CharacterProfile("佩洛伊斯", "累计3次免费线索", "线索沉没成本更低，更容易打出正期望收益"),
    "艾莲": CharacterProfile("艾莲", "R2 排空收藏纪念", "已自动提示排除「收藏纪念」品类", exclude_categories=("收藏纪念",)),
    "赛维里安": CharacterProfile("赛维里安", "拍得线索 +2 完整", "单品锁定更多，直接点棋盘更新精确价值"),
    "菲欧妮": CharacterProfile("菲欧妮", "R2~R4 高抢拍威胁", "注意对手可能提前抢拍，低于B*时果断压价", early_snipe_threat=True),
    "妮可": CharacterProfile("妮可", "R4 已知品质全轮廓", "R4可精准按轮廓×品质查341全图鉴候选"),
}


@dataclass(frozen=True)
class CatalogItem:
    id: str
    name: str
    rarity: Rarity
    width: int
    height: int
    category: str
    price_min: float
    price_max: float
    weight: float = 1.0

    @property
    def area(self) -> int:
        return self.width * self.height

    @property
    def price_mid(self) -> float:
        return 0.5 * (self.price_min + self.price_max)

    @property
    def relative_spread(self) -> float:
        if self.price_mid <= 0:
            return 0.0
        return (self.price_max - self.price_min) / self.price_mid


@dataclass
class BoardBlock:
    """A single detected or manually specified item footprint on the 12x10 board."""

    block_id: int
    row: int
    col: int
    width: int
    height: int
    rarity: Rarity = Rarity.UNKNOWN
    category: Optional[str] = None
    exact_price: Optional[float] = None
    cells: List[Tuple[int, int]] = field(default_factory=list)

    @property
    def area(self) -> int:
        return len(self.cells) if self.cells else self.width * self.height


@dataclass
class ClueConstraints:
    """Joint constraints gathered from public/personal clues and character skills."""

    ref_min: Optional[float] = None
    ref_max: Optional[float] = None
    exact_rarity_counts: Dict[Rarity, int] = field(default_factory=dict)
    min_rarity_counts: Dict[Rarity, int] = field(default_factory=dict)
    max_rarity_counts: Dict[Rarity, int] = field(default_factory=dict)
    max_rarity_cap: Optional[Rarity] = None
    rarity_tile_counts: Dict[Rarity, int] = field(default_factory=dict)
    rarity_value_ranges: Dict[Rarity, Tuple[float, float]] = field(default_factory=dict)
    total_items_exact: Optional[int] = None
    total_items_range: Optional[Tuple[int, int]] = None
    avg_price_range: Optional[Tuple[float, float]] = None
    avg_price_per_tile_range: Optional[Tuple[float, float]] = None
    excluded_categories: List[str] = field(default_factory=list)
    raw_texts: List[str] = field(default_factory=list)


@dataclass
class RiskFlag:
    block_id: int
    row: int
    col: int
    width: int
    height: int
    rarity: Rarity
    reason: str
    volatility_score: float


@dataclass
class ValuationResult:
    venue: Venue
    block_count: int
    sample_count: int
    accepted_samples: int
    used_fallback: bool
    min_val: float
    p10: float
    p25: float
    p50: float
    p62_5: float
    p75: float
    p90: float
    max_val: float
    mean: float
    std: float
    current_bid: float
    clue_cost: float
    profit_prob: float
    expected_net_profit: float
    cvar_10_net: float
    estimated_pass_rebate: float
    optimal_bid_cap: float  # B* from 1.25x asymmetric overbid refund game-theoretic model
    jackpot_4m_prob: float  # Posterior probability of hitting a >= 4,000,000 jackpot item
    assassin_z_prob: float  # Posterior probability of hitting a <= 300,000 Z-rank trap
    bid_button_plan: str
    early_snipe_advice: str
    recommendation: str
    recommendation_level: str  # "BUY" | "CAUTION" | "PASS"
    block_expected_values: Dict[int, Tuple[float, float, float]] = field(default_factory=dict)
    risk_flags: List[RiskFlag] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


@dataclass
class BacktestReport:
    venue: Venue
    rounds: int
    strategies: Dict[str, Dict[str, float]]


@dataclass
class LedgerRecord:
    id: Optional[int]
    timestamp: str
    venue: str
    character: str
    outcome: str  # "WON" | "PASS_REBATE" | "PASS_ZERO"
    clue_cost: float
    bid_price: float
    actual_value: float
    rebate_received: float
    net_profit: float
    predicted_p50: Optional[float] = None
    notes: str = ""
