"""Area-weighted prior calibrator with 2000x match-level Bootstrap 90% confidence intervals.

Inspired by the statistical insight that tile share over-represents larger rarities (Z/S):
    item_count_share[r] proportional to tile_share[r] / mean_tiles[r]
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

import numpy as np

from .catalog import ItemCatalog
from .models import Rarity, Venue


@dataclass
class PriorCalibrationRow:
    rarity: Rarity
    prior_item_share: float
    expected_tile_share: float
    observed_tile_share: float
    calibrated_item_share: float
    ci90_low: float
    ci90_high: float
    tile_bias_pct: float


@dataclass
class PriorCalibrationReport:
    venue: Venue
    match_count: int
    reliability_label: str
    rows: List[PriorCalibrationRow]
    recommended_priors: Dict[str, float]


def mean_tiles_by_rarity(catalog: ItemCatalog) -> Dict[Rarity, float]:
    """Compute average tile footprint per rarity from the loaded 341-item catalog."""
    sums: Dict[Rarity, float] = {r: 0.0 for r in Rarity.item_rarities()}
    cnts: Dict[Rarity, int] = {r: 0 for r in Rarity.item_rarities()}
    for it in catalog.items:
        if it.rarity in sums:
            sums[it.rarity] += float(it.area)
            cnts[it.rarity] += 1
    return {
        r: (sums[r] / cnts[r] if cnts[r] > 0 else 2.5)
        for r in Rarity.item_rarities()
    }


def calibrate_tier_priors(
    catalog: ItemCatalog,
    venue: Venue,
    match_tile_counts: Sequence[Dict[Rarity, int]],
    n_bootstrap: int = 2000,
    seed: int = 2026,
) -> PriorCalibrationReport:
    """Infer true item-count rarity priors from observed per-match tile counts via Bootstrap."""
    rarities = list(Rarity.item_rarities())
    mean_tiles = mean_tiles_by_rarity(catalog)
    v_cfg = catalog.get_venue(venue)
    n_matches = len(match_tile_counts)

    if n_matches == 0:
        return PriorCalibrationReport(
            venue=venue,
            match_count=0,
            reliability_label="无样本（请至少积累 20 局复盘记录）",
            rows=[],
            recommended_priors={r.value: v_cfg.rarity_priors[r] for r in rarities},
        )

    # Matrix shape: (n_matches, 5)
    mat = np.zeros((n_matches, len(rarities)), dtype=np.float64)
    for i, m in enumerate(match_tile_counts):
        for j, r in enumerate(rarities):
            mat[i, j] = float(max(0, m.get(r, 0)))

    avg_t_vec = np.array([mean_tiles[r] for r in rarities], dtype=np.float64)

    def _tile_vec_to_item_share(tile_totals: np.ndarray) -> np.ndarray:
        t_sum = float(np.sum(tile_totals))
        if t_sum <= 0:
            return np.full(len(rarities), 1.0 / len(rarities))
        tile_share = tile_totals / t_sum
        raw_item = tile_share / avg_t_vec
        return raw_item / float(np.sum(raw_item))

    obs_totals = np.sum(mat, axis=0)
    obs_tile_share = obs_totals / max(1.0, float(np.sum(obs_totals)))
    cal_item_share = _tile_vec_to_item_share(obs_totals)

    # Prior expected tile share
    prior_item = np.array([v_cfg.rarity_priors.get(r, 0.05) for r in rarities], dtype=np.float64)
    prior_item /= float(np.sum(prior_item))
    exp_tile_raw = prior_item * avg_t_vec
    exp_tile_share = exp_tile_raw / float(np.sum(exp_tile_raw))

    # Match-level bootstrap (2000 resamples) for 90% CI
    rng = np.random.default_rng(seed)
    boot_shares = np.zeros((n_bootstrap, len(rarities)), dtype=np.float64)
    for b in range(n_bootstrap):
        idx = rng.integers(0, n_matches, size=n_matches)
        boot_shares[b] = _tile_vec_to_item_share(np.sum(mat[idx], axis=0))

    ci_lo = np.percentile(boot_shares, 5, axis=0)
    ci_hi = np.percentile(boot_shares, 95, axis=0)

    if n_matches < 15:
        reliability = f"样本偏少 ({n_matches}局)：仅看趋势方向，暂不建议直接覆盖先验"
    elif n_matches < 50:
        reliability = f"中等样本 ({n_matches}局)：可参考调整，但仍有约 ±5% 波动"
    else:
        reliability = f"样本充足 ({n_matches}局)：置信区间已收敛，可放心写回先验"

    rows: List[PriorCalibrationRow] = []
    rec_priors: Dict[str, float] = {}
    for j, r in enumerate(rarities):
        rows.append(
            PriorCalibrationRow(
                rarity=r,
                prior_item_share=float(prior_item[j]),
                expected_tile_share=float(exp_tile_share[j]),
                observed_tile_share=float(obs_tile_share[j]),
                calibrated_item_share=float(cal_item_share[j]),
                ci90_low=float(ci_lo[j]),
                ci90_high=float(ci_hi[j]),
                tile_bias_pct=float((obs_tile_share[j] - exp_tile_share[j]) * 100.0),
            )
        )
        rec_priors[r.value] = round(float(cal_item_share[j]), 4)

    return PriorCalibrationReport(
        venue=venue,
        match_count=n_matches,
        reliability_label=reliability,
        rows=rows,
        recommended_priors=rec_priors,
    )
