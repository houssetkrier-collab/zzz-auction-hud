"""Clue & price text parser with optional RapidOCR backend."""

from __future__ import annotations

import re
from typing import Iterable, List, Optional, Tuple

import numpy as np

from ..models import ClueConstraints, Rarity

try:
    from rapidocr_onnxruntime import RapidOCR  # type: ignore
except ImportError:
    RapidOCR = None


_NUM_TOKEN = r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*([万wW千kK])?"


def _token_to_float(num_str: str, unit: Optional[str]) -> float:
    val = float(num_str.replace(",", ""))
    if not unit:
        return val
    u = unit.lower()
    if u in ("万", "w"):
        return val * 10000.0
    if u in ("千", "k"):
        return val * 1000.0
    return val


def parse_single_price(text: str) -> Optional[float]:
    """Extract the most plausible numeric bid/price from OCR or manual text."""
    cleaned = text.replace("，", ",").replace(" ", "")
    matches = re.findall(_NUM_TOKEN, cleaned)
    if not matches:
        return None
    values = [_token_to_float(n, u) for n, u in matches]
    return max(values) if values else None


def parse_price_range(text: str) -> Optional[Tuple[float, float]]:
    """Parse a reference valuation range such as '14.0万~43.7万' or '120,000 - 380,000'."""
    cleaned = text.replace("，", ",").replace("～", "~").replace("—", "-").replace("–", "-")
    pattern = re.compile(_NUM_TOKEN + r"\s*[~\-至到]\s*" + _NUM_TOKEN)
    m = pattern.search(cleaned)
    if not m:
        return None
    v1 = _token_to_float(m.group(1), m.group(2))
    v2 = _token_to_float(m.group(3), m.group(4))
    lo, hi = (v1, v2) if v1 <= v2 else (v2, v1)
    if hi <= 0:
        return None
    return lo, hi


def parse_clue_lines(lines: Iterable[str], base: Optional[ClueConstraints] = None) -> ClueConstraints:
    """Parse Chinese/English Auction Tycoon clue statements into ClueConstraints."""
    c = base or ClueConstraints()
    for raw in lines:
        text = raw.strip()
        if not text:
            continue
        c.raw_texts.append(text)
        norm = text.upper().replace(" ", "")

        # 1) Reference valuation range line
        if any(k in norm for k in ("估值", "价值", "参考", "~", "～", "-")):
            rng = parse_price_range(text)
            if rng is not None:
                if "平均" in norm or "均价" in norm:
                    c.avg_price_range = rng
                else:
                    c.ref_min, c.ref_max = rng
                continue

        # 2) Zero rarity clue: e.g. "无Z级藏品" / "不包含S级"
        m_zero = re.search(r"(?:无|没有|不含|不存在)([CBASZ])级?", norm)
        if m_zero:
            r = Rarity(m_zero.group(1))
            c.exact_rarity_counts[r] = 0
            continue

        # 3) At least N of rarity: e.g. "至少包含2件S级" / "S级不少于2个"
        m_min_a = re.search(
            r"(?:至少|不少于|≥|>=)(?:包含|含有|存在|共有|有)?(\d+)[件个]?(?:的)?([CBASZ])级?",
            norm,
        )
        m_min_b = re.search(
            r"([CBASZ])级?(?:藏品)?(?:至少|不少于|≥|>=)(?:有)?(\d+)",
            norm,
        )
        if m_min_a:
            r = Rarity(m_min_a.group(2))
            c.min_rarity_counts[r] = max(c.min_rarity_counts.get(r, 0), int(m_min_a.group(1)))
            continue
        if m_min_b:
            r = Rarity(m_min_b.group(1))
            c.min_rarity_counts[r] = max(c.min_rarity_counts.get(r, 0), int(m_min_b.group(2)))
            continue

        # 4) At most N of rarity: e.g. "至多包含1件Z级" / "Z级不超过1"
        m_max_a = re.search(
            r"(?:至多|最多|不超过|≤|<=)(?:包含|含有|存在|共有|有)?(\d+)[件个]?(?:的)?([CBASZ])级?",
            norm,
        )
        m_max_b = re.search(
            r"([CBASZ])级?(?:藏品)?(?:至多|最多|不超过|≤|<=)(?:有)?(\d+)",
            norm,
        )
        if m_max_a:
            r = Rarity(m_max_a.group(2))
            c.max_rarity_counts[r] = int(m_max_a.group(1))
            continue
        if m_max_b:
            r = Rarity(m_max_b.group(1))
            c.max_rarity_counts[r] = int(m_max_b.group(2))
            continue

        # 5) Exact count of rarity: e.g. "共有2件Z级藏品" / "Z级藏品数量:2" / "Z=2"
        m_ex_a = re.search(r"(?:共有|包含|存在|恰好|有)(\d+)[件个]?(?:的)?([CBASZ])级?", norm)
        m_ex_b = re.search(r"([CBASZ])级?(?:藏品)?(?:数量|共有|有|为|[:=：])(\d+)", norm)
        if m_ex_a:
            r = Rarity(m_ex_a.group(2))
            c.exact_rarity_counts[r] = int(m_ex_a.group(1))
            continue
        if m_ex_b:
            r = Rarity(m_ex_b.group(1))
            c.exact_rarity_counts[r] = int(m_ex_b.group(2))
            continue

        # 6) Total item count
        m_total = re.search(r"(?:总共|共计|共有|藏品总数[:=：]?)(\d+)[件个]?(?:藏品)?", norm)
        if m_total:
            c.total_items_exact = int(m_total.group(1))

    return c


class ClueOcrReader:
    """Optional RapidOCR wrapper that degrades gracefully if OCR package is absent."""

    def __init__(self) -> None:
        self._engine = None
        self._attempted = False

    @property
    def available(self) -> bool:
        return RapidOCR is not None

    def _ensure_engine(self) -> bool:
        if not self.available:
            return False
        if not self._attempted:
            self._attempted = True
            try:
                self._engine = RapidOCR()
            except Exception:
                self._engine = None
        return self._engine is not None

    def read_lines(self, img_bgr: np.ndarray) -> List[str]:
        if not self._ensure_engine() or img_bgr is None or img_bgr.size == 0:
            return []
        try:
            result, _ = self._engine(img_bgr)
            if not result:
                return []
            return [str(item[1]).strip() for item in result if len(item) >= 2 and str(item[1]).strip()]
        except Exception:
            return []

    def read_constraints(
        self,
        ref_crop: Optional[np.ndarray] = None,
        clues_crop: Optional[np.ndarray] = None,
        bid_crop: Optional[np.ndarray] = None,
    ) -> Tuple[ClueConstraints, Optional[float]]:
        lines: List[str] = []
        if ref_crop is not None:
            lines.extend(self.read_lines(ref_crop))
        if clues_crop is not None:
            lines.extend(self.read_lines(clues_crop))
        constraints = parse_clue_lines(lines)

        current_bid: Optional[float] = None
        if bid_crop is not None:
            bid_lines = self.read_lines(bid_crop)
            if bid_lines:
                current_bid = parse_single_price(" ".join(bid_lines))
        return constraints, current_bid
