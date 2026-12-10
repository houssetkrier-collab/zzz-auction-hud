"""Clue & price parser with OCR misread normalization, god-tier clues, and consistency gate."""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np

from ..models import ClueConstraints, RARITY_ORDER, Rarity

try:
    from rapidocr_onnxruntime import RapidOCR  # type: ignore
except ImportError:
    RapidOCR = None


_NUM_TOKEN = r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*([万wW千kK])?"
KNOWN_CATEGORIES = ("音像文件", "收藏纪念", "珠宝饰品", "战术装备", "日用服饰", "工业物资")


def normalize_ocr_text(text: str) -> str:
    """Correct common Chinese game-font OCR confusions before parsing."""
    s = text.strip()
    s = s.replace("，", ",").replace("～", "~").replace("—", "-").replace("–", "-").replace("：", ":")
    # Digit-adjacent letter confusions first: O/o -> 0, l/I -> 1
    s = re.sub(r"(?<=\d)[Oo](?=[\d,\.\s万方萬千干wWkK~-]|$)|(?<=[\d,\.])[Oo](?=\d)", "0", s)
    s = re.sub(r"(?<=\d)[Il](?=[\d,\.\s万方萬千干wWkK~-]|$)", "1", s)
    # Common unit misreads right after digits: 方/萬 -> 万, 干 -> 千
    s = re.sub(r"(\d)\s*[方萬]", r"\1万", s)
    s = re.sub(r"(\d)\s*干", r"\1千", s)
    # Rarity label misreads: "2级" -> "Z级", "5级" -> "S级"
    s = re.sub(r"(?<![0-9])2级", "Z级", s)
    s = re.sub(r"(?<![0-9])5级", "S级", s)
    return s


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
    cleaned = normalize_ocr_text(text).replace(" ", "")
    matches = re.findall(_NUM_TOKEN, cleaned)
    if not matches:
        return None
    values = [_token_to_float(n, u) for n, u in matches]
    # Sanity ceiling: filter OCR gibberish > 200M
    plausible = [v for v in values if 0 <= v <= 200_000_000.0]
    return max(plausible) if plausible else None


def parse_price_range(text: str) -> Optional[Tuple[float, float]]:
    cleaned = normalize_ocr_text(text)
    pattern = re.compile(_NUM_TOKEN + r"\s*[~\-至到]\s*" + _NUM_TOKEN)
    m = pattern.search(cleaned)
    if not m:
        return None
    v1 = _token_to_float(m.group(1), m.group(2))
    v2 = _token_to_float(m.group(3), m.group(4))
    lo, hi = (v1, v2) if v1 <= v2 else (v2, v1)
    if hi <= 0 or hi > 200_000_000.0:
        return None
    return lo, hi


def parse_clue_lines(lines: Iterable[str], base: Optional[ClueConstraints] = None) -> ClueConstraints:
    """Parse Chinese/English Auction Tycoon clues (including god-tier per-tile average & caps)."""
    c = base or ClueConstraints()
    for raw in lines:
        cleaned = normalize_ocr_text(raw)
        if not cleaned:
            continue
        c.raw_texts.append(cleaned)
        norm = cleaned.upper().replace(" ", "")

        # 1) God-tier clue: per-tile average value ("单格均价 8万~12万" or "单格均价=10万")
        if any(k in norm for k in ("单格均价", "格均价", "每格均价", "每格价值", "单格价值")):
            rng = parse_price_range(cleaned)
            if rng is not None:
                c.avg_price_per_tile_range = rng
                continue
            single = parse_single_price(cleaned)
            if single is not None and single > 0:
                c.avg_price_per_tile_range = (single * 0.92, single * 1.08)
                continue

        # 2) Highest rarity cap ("最高品质为S级" / "本场最高A级")
        m_cap = re.search(r"最高(?:品质)?(?:为|是)?([CBASZ])级?", norm)
        if m_cap:
            c.max_rarity_cap = Rarity(m_cap.group(1))
            continue

        # 3) Excluded category ("无收藏纪念" / "不含工业物资" / "排除音像文件")
        if any(k in cleaned for k in ("无", "不含", "没有", "排除", "排空")):
            matched_cat = False
            for cat in KNOWN_CATEGORIES:
                if cat in cleaned:
                    if cat not in c.excluded_categories:
                        c.excluded_categories.append(cat)
                    matched_cat = True
            if matched_cat:
                continue

        # 4) Rarity total tiles ("Z级总占格=8" / "S级共占12格")
        m_tiles = re.search(r"([CBASZ])级?(?:藏品)?(?:总占格|共占|占格数?)[:=]?(\d+)格?", norm)
        if m_tiles:
            c.rarity_tile_counts[Rarity(m_tiles.group(1))] = int(m_tiles.group(2))
            continue

        # 5) Rarity total value ("Z级总价值 120万~240万" / "S级总价=80万")
        m_rval = re.search(r"([CBASZ])级?(?:藏品)?(?:总价值|总价)", norm)
        if m_rval:
            r = Rarity(m_rval.group(1))
            rng = parse_price_range(cleaned)
            if rng is not None:
                c.rarity_value_ranges[r] = rng
                continue
            single = parse_single_price(cleaned)
            if single is not None and single > 0:
                c.rarity_value_ranges[r] = (single * 0.95, single * 1.05)
                continue

        # 6) General reference valuation range or average item price
        if any(k in norm for k in ("估值", "价值", "参考", "~", "-")):
            rng = parse_price_range(cleaned)
            if rng is not None:
                if "平均" in norm or "均价" in norm:
                    c.avg_price_range = rng
                else:
                    c.ref_min, c.ref_max = rng
                continue

        # 7) Zero rarity clue
        m_zero = re.search(r"(?:无|没有|不含|不存在)([CBASZ])级?", norm)
        if m_zero:
            c.exact_rarity_counts[Rarity(m_zero.group(1))] = 0
            continue

        # 8) At least N of rarity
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

        # 9) At most N of rarity
        m_max_a = re.search(
            r"(?:至多|最多|不超过|≤|<=)(?:包含|含有|存在|共有|有)?(\d+)[件个]?(?:的)?([CBASZ])级?",
            norm,
        )
        m_max_b = re.search(
            r"([CBASZ])级?(?:藏品)?(?:至多|最多|不超过|≤|<=)(?:有)?(\d+)",
            norm,
        )
        if m_max_a:
            c.max_rarity_counts[Rarity(m_max_a.group(2))] = int(m_max_a.group(1))
            continue
        if m_max_b:
            c.max_rarity_counts[Rarity(m_max_b.group(1))] = int(m_max_b.group(2))
            continue

        # 10) Exact count of rarity
        m_ex_a = re.search(r"(?:共有|包含|存在|恰好|有)(\d+)[件个]?(?:的)?([CBASZ])级?", norm)
        m_ex_b = re.search(r"([CBASZ])级?(?:藏品)?(?:数量|共有|有|为|[:=])(\d+)", norm)
        if m_ex_a:
            c.exact_rarity_counts[Rarity(m_ex_a.group(2))] = int(m_ex_a.group(1))
            continue
        if m_ex_b:
            c.exact_rarity_counts[Rarity(m_ex_b.group(1))] = int(m_ex_b.group(2))
            continue

        # 11) Total item count
        m_total = re.search(r"(?:总共|共计|共有|藏品总数[:=]?)(\d+)[件个]?(?:藏品)?", norm)
        if m_total:
            c.total_items_exact = int(m_total.group(1))

    return c


def validate_constraints_consistency(
    constraints: ClueConstraints,
    detected_blocks: int = 0,
) -> List[str]:
    """Consistency gate catching contradictory or OCR-corrupted clues before evaluation."""
    warnings: List[str] = []
    if constraints.ref_min is not None and constraints.ref_max is not None:
        if constraints.ref_min > constraints.ref_max:
            warnings.append("官方参考估值下限大于上限，已忽略异常区间")
            constraints.ref_min, constraints.ref_max = None, None
        elif constraints.ref_max > 60_000_000.0:
            warnings.append("OCR 读出异常超大估值(>6000万)，已自动拦截")
            constraints.ref_min, constraints.ref_max = None, None

    if detected_blocks > 0:
        exact_sum = sum(constraints.exact_rarity_counts.values())
        if exact_sum > detected_blocks:
            warnings.append(f"精确品质计数总和({exact_sum})超过当前识别块数({detected_blocks})")

    for r in Rarity.item_rarities():
        lo = constraints.min_rarity_counts.get(r)
        hi = constraints.max_rarity_counts.get(r)
        if lo is not None and hi is not None and lo > hi:
            warnings.append(f"{r.value}级数量下限({lo})大于上限({hi})，已清除冲突项")
            constraints.min_rarity_counts.pop(r, None)
            constraints.max_rarity_counts.pop(r, None)

    if constraints.max_rarity_cap in RARITY_ORDER:
        cap_ord = RARITY_ORDER[constraints.max_rarity_cap]
        for r, cnt in list(constraints.exact_rarity_counts.items()):
            if RARITY_ORDER.get(r, -1) > cap_ord and cnt > 0:
                warnings.append(f"线索冲突：最高品质为{constraints.max_rarity_cap.value}级，但指定了{r.value}={cnt}")

    return warnings


class ClueOcrReader:
    """Optional RapidOCR wrapper with fast config (no cls) and per-crop frame hash caching."""

    def __init__(self) -> None:
        self._engine = None
        self._attempted = False
        self._cache: Dict[bytes, List[str]] = {}

    @property
    def available(self) -> bool:
        return RapidOCR is not None

    def _ensure_engine(self) -> bool:
        if not self.available:
            return False
        if not self._attempted:
            self._attempted = True
            try:
                # Game UI text is always horizontal; disabling cls & capping threads cuts latency & CPU spikes
                self._engine = RapidOCR(
                    use_cls=False,
                    intra_op_num_threads=2,
                    inter_op_num_threads=1,
                )
            except TypeError:
                try:
                    self._engine = RapidOCR()
                except Exception:
                    self._engine = None
            except Exception:
                self._engine = None
        return self._engine is not None

    @staticmethod
    def _crop_signature(img_bgr: np.ndarray) -> bytes:
        h, w = img_bgr.shape[:2]
        step_y = max(1, h // 16)
        step_x = max(1, w // 32)
        sample = img_bgr[::step_y, ::step_x]
        return (sample // 16).tobytes()

    def read_lines(self, img_bgr: np.ndarray, use_cache: bool = True) -> List[str]:
        if not self._ensure_engine() or img_bgr is None or img_bgr.size == 0:
            return []
        sig: Optional[bytes] = None
        if use_cache:
            sig = self._crop_signature(img_bgr)
            cached = self._cache.get(sig)
            if cached is not None:
                return list(cached)
        try:
            result, _ = self._engine(img_bgr, use_cls=False)
            lines = (
                [str(item[1]).strip() for item in result if len(item) >= 2 and str(item[1]).strip()]
                if result
                else []
            )
            if sig is not None:
                if len(self._cache) >= 64:
                    self._cache.clear()
                self._cache[sig] = lines
            return list(lines)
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
