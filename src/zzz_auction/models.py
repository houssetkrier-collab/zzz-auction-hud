"""Core data models for ZZZ Auction HUD."""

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
    total_items_exact: Optional[int] = None
    total_items_range: Optional[Tuple[int, int]] = None
    avg_price_range: Optional[Tuple[float, float]] = None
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
    recommendation: str
    recommendation_level: str  # "BUY" | "CAUTION" | "PASS"
    risk_flags: List[RiskFlag] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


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
