"""Constrained Bayesian particle valuation, 1.25x refund game-theory solver, and strategy backtester."""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from .catalog import ItemCatalog
from .models import (
    BacktestReport,
    BoardBlock,
    ClueConstraints,
    RARITY_ORDER,
    Rarity,
    RiskFlag,
    ValuationResult,
    Venue,
)


def solve_optimal_bid_cap(
    value_samples: np.ndarray,
    rebate_rate: float = 0.25,
    safety_margin: float = 0.0,
) -> float:
    """Solve B* satisfying E[V - B] - rebate_rate * E[max(0, B - V)] >= safety_margin.

    Under ZZZ Auction Tycoon's 25% overbid refund rule, winning at price B yields (V - B),
    while passing when an opponent overbids at B yields rebate_rate * max(0, B - V).
    Hence incremental edge over passing is f(B) = E[V - B] - r * E[max(0, B - V)],
    which is strictly decreasing in B and solved cleanly by binary search.
    """
    if value_samples.size == 0:
        return 0.0
    lo = 0.0
    hi = float(np.max(value_samples))
    if hi <= 0.0:
        return 0.0

    for _ in range(36):
        mid = 0.5 * (lo + hi)
        edge = float(np.mean(value_samples - mid) - rebate_rate * np.mean(np.maximum(0.0, mid - value_samples)))
        if edge >= safety_margin:
            lo = mid
        else:
            hi = mid
    return lo


def format_bid_button_plan(
    current_bid: float,
    target_cap: float,
    bid_steps: Tuple[float, float],
) -> str:
    """Translate gap between current_bid and optimal B* into venue +step button presses."""
    small_step, big_step = sorted((max(1.0, bid_steps[0]), max(1.0, bid_steps[1])))
    if target_cap <= 0:
        return "暂无加价建议"
    gap = target_cap - max(0.0, current_bid)
    if gap <= 0:
        return f"已超过最优止损上限（超价 {abs(gap)/10000:.1f}万），切勿继续加价"

    n_big = int(gap // big_step)
    rem = gap - n_big * big_step
    n_small = int(rem // small_step)
    parts: List[str] = []
    if n_big > 0:
        parts.append(f"{n_big}×+{big_step/10000:g}万")
    if n_small > 0:
        parts.append(f"{n_small}×+{small_step/10000:g}万")
    if not parts:
        return f"距止损上限仅剩 {gap/10000:.1f}万（低于最小加价档 +{small_step/10000:g}万，慎跟）"
    return "安全加价空间：" + " + ".join(parts) + f"（上限 {target_cap/10000:.1f}万）"


class ValuationEngine:
    """Computes constrained posterior distributions, B* optimal bid cap, and risk radars."""

    def __init__(self, catalog: ItemCatalog, seed: Optional[int] = None) -> None:
        self.catalog = catalog
        self._seed = seed

    def evaluate(
        self,
        blocks: Sequence[BoardBlock],
        venue: Venue = Venue.TYCOON,
        constraints: Optional[ClueConstraints] = None,
        current_bid: float = 0.0,
        clue_cost: float = 0.0,
        num_samples: int = 12000,
    ) -> ValuationResult:
        constraints = constraints or ClueConstraints()
        active_blocks = [b for b in blocks if b.rarity != Rarity.EMPTY and b.area > 0]
        venue_cfg = self.catalog.get_venue(venue)

        if not active_blocks:
            return ValuationResult(
                venue=venue,
                block_count=0,
                sample_count=0,
                accepted_samples=0,
                used_fallback=True,
                min_val=0.0,
                p10=0.0,
                p25=0.0,
                p50=0.0,
                p62_5=0.0,
                p75=0.0,
                p90=0.0,
                max_val=0.0,
                mean=0.0,
                std=0.0,
                current_bid=current_bid,
                clue_cost=clue_cost,
                profit_prob=0.0,
                expected_net_profit=-clue_cost,
                cvar_10_net=-clue_cost,
                estimated_pass_rebate=0.0,
                optimal_bid_cap=0.0,
                jackpot_4m_prob=0.0,
                assassin_z_prob=0.0,
                bid_button_plan="请先按 F9 识图或点击 12×10 棋盘",
                early_snipe_advice="等待盘面数据以评估提前抢拍收益",
                recommendation="盘面暂无有效藏品块，请先识图或点选棋盘格子",
                recommendation_level="CAUTION",
                block_expected_values={},
                risk_flags=[],
                notes=["未检测到藏品轮廓"],
            )

        rng = np.random.default_rng(self._seed)
        notes: List[str] = []

        # Build per-block legal rarity sets (structural catalog invariants + max_rarity_cap)
        block_valid_rarities = self._compute_block_valid_rarities(active_blocks, constraints)
        block_tables = self._build_sampling_tables(
            active_blocks, venue, block_valid_rarities, constraints.excluded_categories
        )

        # Sample total board values + per-block value matrix + rarity counts/tiles/values
        batch = self._sample_batch(
            active_blocks=active_blocks,
            block_tables=block_tables,
            block_valid_rarities=block_valid_rarities,
            venue_priors=venue_cfg.rarity_priors,
            constraints=constraints,
            num_samples=num_samples,
            rng=rng,
            notes=notes,
        )
        totals, blk_vals, counts_mat, tiles_mat, rval_mat, has_jackpot, has_assassin = batch
        total_tiles = sum(b.area for b in active_blocks)

        mask = self._filter_mask(
            totals=totals,
            counts_mat=counts_mat,
            tiles_mat=tiles_mat,
            rval_mat=rval_mat,
            n_blocks=len(active_blocks),
            total_tiles=total_tiles,
            constraints=constraints,
        )
        idx_acc = np.flatnonzero(mask)
        used_fallback = False

        # Adaptive second pass when tight constraints leave too few particles
        has_hard_filters = any(
            (
                constraints.ref_min is not None,
                constraints.ref_max is not None,
                bool(constraints.min_rarity_counts),
                bool(constraints.max_rarity_counts),
                bool(constraints.rarity_tile_counts),
                bool(constraints.rarity_value_ranges),
                constraints.avg_price_range is not None,
                constraints.avg_price_per_tile_range is not None,
            )
        )
        total_drawn = num_samples
        if idx_acc.size < 250 and has_hard_filters:
            b2 = self._sample_batch(
                active_blocks=active_blocks,
                block_tables=block_tables,
                block_valid_rarities=block_valid_rarities,
                venue_priors=venue_cfg.rarity_priors,
                constraints=constraints,
                num_samples=num_samples * 3,
                rng=rng,
                notes=[],
            )
            totals = np.concatenate([totals, b2[0]])
            blk_vals = np.concatenate([blk_vals, b2[1]], axis=0)
            counts_mat = np.concatenate([counts_mat, b2[2]], axis=0)
            tiles_mat = np.concatenate([tiles_mat, b2[3]], axis=0)
            rval_mat = np.concatenate([rval_mat, b2[4]], axis=0)
            has_jackpot = np.concatenate([has_jackpot, b2[5]])
            has_assassin = np.concatenate([has_assassin, b2[6]])
            total_drawn += num_samples * 3
            mask = self._filter_mask(
                totals=totals,
                counts_mat=counts_mat,
                tiles_mat=tiles_mat,
                rval_mat=rval_mat,
                n_blocks=len(active_blocks),
                total_tiles=total_tiles,
                constraints=constraints,
            )
            idx_acc = np.flatnonzero(mask)

        if idx_acc.size < 30:
            used_fallback = True
            if constraints.ref_min is not None or constraints.ref_max is not None:
                lo = constraints.ref_min if constraints.ref_min is not None else -np.inf
                hi = constraints.ref_max if constraints.ref_max is not None else np.inf
                dist = np.maximum(0.0, lo - totals) + np.maximum(0.0, totals - hi)
                idx_acc = np.argsort(dist)[: max(200, totals.size // 20)]
                notes.append("参考估值或线索与盘面存在偏差，已切换最近似样本软拟合")
            else:
                idx_acc = np.arange(totals.size)
                notes.append("约束过紧，已回退到结构先验分布")

        accepted = totals[idx_acc]
        acc_blk = blk_vals[idx_acc]
        jackpot_4m_prob = float(np.mean(has_jackpot[idx_acc]))
        assassin_z_prob = float(np.mean(has_assassin[idx_acc]))

        # Per-block posterior conditional (mean, p10, p90) for X-ray board preview
        block_ev_map: Dict[int, Tuple[float, float, float]] = {}
        for i, blk in enumerate(active_blocks):
            col = acc_blk[:, i]
            b_mean = float(np.mean(col))
            b_lo, b_hi = np.percentile(col, [10, 90])
            block_ev_map[blk.block_id] = (b_mean, float(b_lo), float(b_hi))

        q10, q25, q50, q625, q75, q90 = np.percentile(accepted, [10, 25, 50, 62.5, 75, 90])
        mean_val = float(np.mean(accepted))
        std_val = float(np.std(accepted))
        min_val = float(np.min(accepted))
        max_val = float(np.max(accepted))

        # 1.25x asymmetric overbid refund game-theoretic optimal bid cap B*
        rebate_rate = venue_cfg.overbid_rebate_rate
        optimal_cap = solve_optimal_bid_cap(accepted, rebate_rate=rebate_rate, safety_margin=0.0)
        bid_plan = format_bid_button_plan(current_bid, optimal_cap, venue_cfg.bid_steps)

        # Profit & risk analysis
        total_outlay = max(0.0, current_bid) + max(0.0, clue_cost)
        net_samples = accepted - total_outlay
        profit_prob = float(np.mean(net_samples > 0.0)) if current_bid > 0 else 1.0
        marginal_win_prob = float(np.mean(accepted > current_bid)) if current_bid > 0 else 1.0
        expected_net = float(np.mean(net_samples))
        worst_k = max(1, int(0.10 * net_samples.size))
        cvar_10_net = float(np.mean(np.partition(net_samples, worst_k - 1)[:worst_k]))

        if current_bid > 0:
            overbid_excess = np.maximum(0.0, current_bid - accepted)
            estimated_rebate = float(np.mean(overbid_excess) * rebate_rate)
        else:
            estimated_rebate = 0.0

        risk_flags = self._detect_risk_flags(active_blocks, venue, constraints.excluded_categories)
        early_snipe = self._evaluate_early_snipe(
            active_blocks=active_blocks,
            current_bid=current_bid,
            optimal_cap=optimal_cap,
            mean_val=mean_val,
            std_val=std_val,
            jackpot_4m_prob=jackpot_4m_prob,
        )
        rec_text, rec_level = self._recommend_action(
            current_bid=current_bid,
            optimal_cap=optimal_cap,
            p25=float(q25),
            p50=float(q50),
            mean_val=mean_val,
            marginal_win_prob=marginal_win_prob,
            estimated_rebate=estimated_rebate,
            jackpot_4m_prob=jackpot_4m_prob,
            assassin_z_prob=assassin_z_prob,
            has_risk=bool(risk_flags),
        )

        return ValuationResult(
            venue=venue,
            block_count=len(active_blocks),
            sample_count=total_drawn,
            accepted_samples=int(accepted.size),
            used_fallback=used_fallback,
            min_val=min_val,
            p10=float(q10),
            p25=float(q25),
            p50=float(q50),
            p62_5=float(q625),
            p75=float(q75),
            p90=float(q90),
            max_val=max_val,
            mean=mean_val,
            std=std_val,
            current_bid=current_bid,
            clue_cost=clue_cost,
            profit_prob=profit_prob,
            expected_net_profit=expected_net,
            cvar_10_net=cvar_10_net,
            estimated_pass_rebate=estimated_rebate,
            optimal_bid_cap=optimal_cap,
            jackpot_4m_prob=jackpot_4m_prob,
            assassin_z_prob=assassin_z_prob,
            bid_button_plan=bid_plan,
            early_snipe_advice=early_snipe,
            recommendation=rec_text,
            recommendation_level=rec_level,
            block_expected_values=block_ev_map,
            risk_flags=risk_flags,
            notes=notes,
        )

    def run_strategy_backtest(
        self,
        venue: Venue = Venue.TYCOON,
        rounds: int = 100,
    ) -> BacktestReport:
        """Simulate N multi-player matches on the 341-item catalog to compare bidding strategies."""
        rng = np.random.default_rng(self._seed or 2026)
        v_cfg = self.catalog.get_venue(venue)
        item_rarities = list(Rarity.item_rarities())
        probs = np.array([v_cfg.rarity_priors.get(r, 0.05) for r in item_rarities], dtype=np.float64)
        probs /= probs.sum()

        by_r: Dict[Rarity, List] = {r: [it for it in self.catalog.items if it.rarity == r] for r in item_rarities}
        shapes_fallback = list(self.catalog.items)
        rebate = v_cfg.overbid_rebate_rate

        stats: Dict[str, Dict[str, float]] = {
            "1.25x博弈最优(B*)": {"net": 0.0, "wins": 0.0, "rebates": 0.0},
            "保守保险流(P25)": {"net": 0.0, "wins": 0.0, "rebates": 0.0},
            "激进追高流(P62.5)": {"net": 0.0, "wins": 0.0, "rebates": 0.0},
        }

        for _ in range(rounds):
            # Generate 9~13 random true catalog items
            n_items = int(rng.integers(9, 14))
            chosen_rarities = rng.choice(len(item_rarities), size=n_items, p=probs)
            true_items = []
            for rc in chosen_rarities:
                pool = by_r[item_rarities[int(rc)]] or shapes_fallback
                true_items.append(pool[int(rng.integers(0, len(pool)))])

            true_val = sum(it.price_mid for it in true_items)
            # Reveal ~45% of rarities, rest unknown silhouette
            blocks: List[BoardBlock] = []
            for idx, it in enumerate(true_items, start=1):
                revealed = bool(rng.random() < 0.45)
                blocks.append(
                    BoardBlock(
                        block_id=idx,
                        row=0,
                        col=0,
                        width=it.width,
                        height=it.height,
                        rarity=it.rarity if revealed else Rarity.UNKNOWN,
                    )
                )

            # Evaluate posterior quickly (800 samples per simulated match)
            res = self.evaluate(blocks=blocks, venue=venue, num_samples=800)
            # Simulate strongest opponent bid around noisy true value (0.65x ~ 1.30x)
            opp_bid = max(10000.0, true_val * float(rng.normal(0.96, 0.22)))

            caps = {
                "1.25x博弈最优(B*)": res.optimal_bid_cap,
                "保守保险流(P25)": res.p25,
                "激进追高流(P62.5)": res.p62_5,
            }
            for name, cap in caps.items():
                if cap > opp_bid:
                    win_price = min(cap, opp_bid * 1.03)
                    stats[name]["net"] += true_val - win_price
                    stats[name]["wins"] += 1.0
                else:
                    if opp_bid > true_val:
                        stats[name]["net"] += rebate * (opp_bid - true_val)
                        stats[name]["rebates"] += 1.0

        for name, st in stats.items():
            st["avg_net"] = st["net"] / max(1, rounds)
            st["win_rate"] = st["wins"] / max(1, rounds)

        return BacktestReport(venue=venue, rounds=rounds, strategies=stats)

    def _compute_block_valid_rarities(
        self,
        blocks: Sequence[BoardBlock],
        constraints: ClueConstraints,
    ) -> List[Set[Rarity]]:
        cap_ord = RARITY_ORDER[constraints.max_rarity_cap] if constraints.max_rarity_cap in RARITY_ORDER else 99
        valid_list: List[Set[Rarity]] = []
        for blk in blocks:
            if blk.rarity in Rarity.item_rarities():
                valid_list.append({blk.rarity})
                continue
            structural = self.catalog.valid_rarities_for_shape(
                blk.width, blk.height, excluded_categories=constraints.excluded_categories
            )
            capped = {r for r in structural if RARITY_ORDER[r] <= cap_ord}
            valid_list.append(capped if capped else structural)
        return valid_list

    def _build_sampling_tables(
        self,
        blocks: Sequence[BoardBlock],
        venue: Venue,
        block_valid_rarities: Sequence[Set[Rarity]],
        excluded_categories: Sequence[str],
    ) -> List[Dict[Rarity, Tuple[np.ndarray, np.ndarray, np.ndarray]]]:
        tables: List[Dict[Rarity, Tuple[np.ndarray, np.ndarray, np.ndarray]]] = []
        for blk, valid_rs in zip(blocks, block_valid_rarities):
            blk_map: Dict[Rarity, Tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
            for r in valid_rs:
                cands = self.catalog.candidates_for(
                    rarity=r,
                    width=blk.width,
                    height=blk.height,
                    category=blk.category,
                    excluded_categories=excluded_categories,
                )
                weights = np.array([c.weight for c in cands], dtype=np.float64)
                weights /= weights.sum()
                lows = np.empty(len(cands), dtype=np.float64)
                highs = np.empty(len(cands), dtype=np.float64)
                for idx, c in enumerate(cands):
                    lo, hi = self.catalog.calibrated_price_range(c, venue)
                    lows[idx] = lo
                    highs[idx] = hi
                blk_map[r] = (weights, lows, highs)
            tables.append(blk_map)
        return tables

    def _sample_batch(
        self,
        active_blocks: Sequence[BoardBlock],
        block_tables: List[Dict[Rarity, Tuple[np.ndarray, np.ndarray, np.ndarray]]],
        block_valid_rarities: Sequence[Set[Rarity]],
        venue_priors: Dict[Rarity, float],
        constraints: ClueConstraints,
        num_samples: int,
        rng: np.random.Generator,
        notes: List[str],
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        item_rarities = Rarity.item_rarities()
        rarity_to_idx = {r: i for i, r in enumerate(item_rarities)}
        n_blocks = len(active_blocks)
        areas = np.array([b.area for b in active_blocks], dtype=np.int16)

        assigned = np.empty((num_samples, n_blocks), dtype=np.int8)
        known_counts = {r: 0 for r in item_rarities}
        unknown_indices: List[int] = []

        for idx, blk in enumerate(active_blocks):
            if blk.rarity in rarity_to_idx:
                assigned[:, idx] = rarity_to_idx[blk.rarity]
                known_counts[blk.rarity] += 1
            else:
                unknown_indices.append(idx)

        # Effective exact counts (including max_rarity_cap -> 0 for rarities above cap)
        effective_exact = dict(constraints.exact_rarity_counts)
        if constraints.max_rarity_cap in RARITY_ORDER:
            cap_ord = RARITY_ORDER[constraints.max_rarity_cap]
            for r in item_rarities:
                if RARITY_ORDER[r] > cap_ord:
                    effective_exact[r] = 0

        n_unk = len(unknown_indices)
        if n_unk > 0:
            excluded_from_free: Set[Rarity] = set()
            mandatory_rarities: List[Rarity] = []
            for r, exact_total in effective_exact.items():
                if r not in rarity_to_idx:
                    continue
                rem = exact_total - known_counts[r]
                if rem < 0:
                    notes.append(f"线索要求 {r.value} 级={exact_total}，但盘面已识别出 {known_counts[r]} 个")
                    excluded_from_free.add(r)
                else:
                    mandatory_rarities.extend([r] * rem)
                    excluded_from_free.add(r)

            for r, max_total in constraints.max_rarity_counts.items():
                if r in rarity_to_idx and known_counts[r] >= max_total:
                    excluded_from_free.add(r)

            # Respect per-block structural valid rarities when assigning unknown blocks
            unk_matrix = np.full((num_samples, n_unk), -1, dtype=np.int8)

            # 1) Place mandatory exact rarities on eligible unknown blocks (structural shape respected)
            if mandatory_rarities:
                # Group mandatory slots by rarity for fast vectorized placement
                req_counts: Dict[Rarity, int] = {}
                for r in mandatory_rarities:
                    req_counts[r] = req_counts.get(r, 0) + 1
                # Place rarest / most constrained rarities first (e.g. Z before C)
                for r in sorted(req_counts.keys(), key=lambda x: -RARITY_ORDER[x]):
                    k_need = req_counts[r]
                    elig_local = [li for li, bi in enumerate(unknown_indices) if r in block_valid_rarities[bi]]
                    if not elig_local:
                        notes.append(f"盘面未知轮廓在图鉴中均无合法 {r.value} 级形状，已放宽匹配")
                        elig_local = list(range(n_unk))
                    r_code = rarity_to_idx[r]
                    elig_arr = np.array(elig_local, dtype=np.int32)
                    # Vectorized random selection among still-unfilled eligible slots
                    scores = rng.random((num_samples, elig_arr.size))
                    already_filled = unk_matrix[:, elig_arr] >= 0
                    scores = np.where(already_filled, 2.0, scores)
                    k_place = min(k_need, elig_arr.size)
                    chosen_pos = np.argpartition(scores, k_place - 1, axis=1)[:, :k_place]
                    rows_idx = np.arange(num_samples)[:, None]
                    target_cols = elig_arr[chosen_pos]
                    can_write = unk_matrix[rows_idx, target_cols] < 0
                    unk_matrix[rows_idx, target_cols] = np.where(can_write, r_code, unk_matrix[rows_idx, target_cols])

            # 2) Fill remaining unassigned unknown slots according to per-block structural valid rarities & venue priors
            for local_i, blk_idx in enumerate(unknown_indices):
                unfilled = np.flatnonzero(unk_matrix[:, local_i] < 0)
                if unfilled.size == 0:
                    continue
                allowed = [r for r in item_rarities if r in block_valid_rarities[blk_idx] and r not in excluded_from_free]
                if not allowed:
                    allowed = [r for r in item_rarities if r in block_valid_rarities[blk_idx]] or list(item_rarities)
                codes = np.array([rarity_to_idx[r] for r in allowed], dtype=np.int8)
                p = np.array([venue_priors.get(r, 0.05) for r in allowed], dtype=np.float64)
                p /= p.sum()
                unk_matrix[unfilled, local_i] = rng.choice(codes, size=unfilled.size, p=p)

            for local_i, blk_idx in enumerate(unknown_indices):
                assigned[:, blk_idx] = unk_matrix[:, local_i]

        # Sample prices block by block (vectorized) and retain per-block values for X-ray board
        blk_vals = np.zeros((num_samples, n_blocks), dtype=np.float64)
        has_jackpot = np.zeros(num_samples, dtype=bool)
        has_assassin = np.zeros(num_samples, dtype=bool)
        z_code = rarity_to_idx[Rarity.Z]

        for blk_idx, blk in enumerate(active_blocks):
            if blk.exact_price is not None and blk.exact_price > 0:
                val = float(blk.exact_price)
                blk_vals[:, blk_idx] = val
                if val >= 3_800_000.0:
                    has_jackpot |= True
                if blk.rarity == Rarity.Z and val <= 300_000.0:
                    has_assassin |= True
                continue

            blk_r_col = assigned[:, blk_idx]
            col_prices = np.empty(num_samples, dtype=np.float64)
            for r, (weights, lows, highs) in block_tables[blk_idx].items():
                r_code = rarity_to_idx[r]
                positions = np.flatnonzero(blk_r_col == r_code)
                if positions.size == 0:
                    continue
                chosen = rng.choice(len(weights), size=positions.size, p=weights)
                lo_c = lows[chosen]
                hi_c = highs[chosen]
                span = hi_c - lo_c
                u = rng.beta(2.0, 2.0, size=positions.size)
                sampled = lo_c + u * span
                col_prices[positions] = sampled
                if r_code == z_code:
                    has_jackpot[positions] |= sampled >= 3_800_000.0
                    has_assassin[positions] |= sampled <= 300_000.0
            blk_vals[:, blk_idx] = col_prices

        totals = np.sum(blk_vals, axis=1)

        counts_mat = np.zeros((num_samples, len(item_rarities)), dtype=np.int16)
        tiles_mat = np.zeros((num_samples, len(item_rarities)), dtype=np.int16)
        rval_mat = np.zeros((num_samples, len(item_rarities)), dtype=np.float64)
        for r_code in range(len(item_rarities)):
            eq = assigned == r_code
            counts_mat[:, r_code] = np.sum(eq, axis=1)
            tiles_mat[:, r_code] = np.sum(eq * areas[None, :], axis=1)
            rval_mat[:, r_code] = np.sum(np.where(eq, blk_vals, 0.0), axis=1)

        return totals, blk_vals, counts_mat, tiles_mat, rval_mat, has_jackpot, has_assassin

    @staticmethod
    def _filter_mask(
        totals: np.ndarray,
        counts_mat: np.ndarray,
        tiles_mat: np.ndarray,
        rval_mat: np.ndarray,
        n_blocks: int,
        total_tiles: int,
        constraints: ClueConstraints,
    ) -> np.ndarray:
        mask = np.ones(totals.shape[0], dtype=bool)
        rarity_to_idx = {r: i for i, r in enumerate(Rarity.item_rarities())}

        if constraints.ref_min is not None:
            mask &= totals >= constraints.ref_min
        if constraints.ref_max is not None:
            mask &= totals <= constraints.ref_max

        if constraints.avg_price_range is not None and n_blocks > 0:
            avg_lo, avg_hi = constraints.avg_price_range
            mask &= (totals >= avg_lo * n_blocks) & (totals <= avg_hi * n_blocks)

        if constraints.avg_price_per_tile_range is not None and total_tiles > 0:
            t_lo, t_hi = constraints.avg_price_per_tile_range
            mask &= (totals >= t_lo * total_tiles) & (totals <= t_hi * total_tiles)

        for r, min_c in constraints.min_rarity_counts.items():
            if r in rarity_to_idx:
                mask &= counts_mat[:, rarity_to_idx[r]] >= min_c

        for r, max_c in constraints.max_rarity_counts.items():
            if r in rarity_to_idx:
                mask &= counts_mat[:, rarity_to_idx[r]] <= max_c

        for r, req_tiles in constraints.rarity_tile_counts.items():
            if r in rarity_to_idx:
                mask &= tiles_mat[:, rarity_to_idx[r]] == req_tiles

        for r, (v_lo, v_hi) in constraints.rarity_value_ranges.items():
            if r in rarity_to_idx:
                col = rval_mat[:, rarity_to_idx[r]]
                mask &= (col >= v_lo) & (col <= v_hi)

        return mask

    def _detect_risk_flags(
        self,
        blocks: Sequence[BoardBlock],
        venue: Venue,
        excluded_categories: Sequence[str],
    ) -> List[RiskFlag]:
        flags: List[RiskFlag] = []
        for blk in blocks:
            if blk.exact_price is not None:
                continue
            if blk.rarity == Rarity.Z:
                cands = self.catalog.candidates_for(
                    Rarity.Z, blk.width, blk.height, blk.category, excluded_categories=excluded_categories
                )
                lows = [self.catalog.calibrated_price_range(c, venue)[0] for c in cands]
                highs = [self.catalog.calibrated_price_range(c, venue)[1] for c in cands]
                lo, hi = min(lows), max(highs)
                spread = (hi - lo) / max(1.0, 0.5 * (hi + lo))
                if lo <= 300_000.0 or spread >= 0.85:
                    flags.append(
                        RiskFlag(
                            block_id=blk.block_id,
                            row=blk.row,
                            col=blk.col,
                            width=blk.width,
                            height=blk.height,
                            rarity=blk.rarity,
                            reason=f"Z级高方差块({blk.width}x{blk.height})，含低价刺客({lo/10000:.0f}w~{hi/10000:.0f}w)",
                            volatility_score=round(spread, 2),
                        )
                    )
            elif blk.rarity == Rarity.UNKNOWN and blk.area >= 4:
                valid = self.catalog.valid_rarities_for_shape(
                    blk.width, blk.height, excluded_categories=excluded_categories
                )
                hint = "/".join(r.value for r in sorted(valid, key=lambda x: -RARITY_ORDER[x]))
                flags.append(
                    RiskFlag(
                        block_id=blk.block_id,
                        row=blk.row,
                        col=blk.col,
                        width=blk.width,
                        height=blk.height,
                        rarity=blk.rarity,
                        reason=f"大轮廓未揭露({blk.width}x{blk.height}，合法品质:{hint})，建议优先补线索",
                        volatility_score=0.75,
                    )
                )
        return flags

    @staticmethod
    def _evaluate_early_snipe(
        active_blocks: Sequence[BoardBlock],
        current_bid: float,
        optimal_cap: float,
        mean_val: float,
        std_val: float,
        jackpot_4m_prob: float,
    ) -> str:
        """Assess whether early sniping beats waiting for additional clues (VoI heuristic)."""
        unknown_ratio = sum(1 for b in active_blocks if b.rarity == Rarity.UNKNOWN) / max(1, len(active_blocks))
        cv = std_val / max(1.0, mean_val)
        if current_bid > 0 and current_bid > optimal_cap:
            return "提前抢拍：❌ 极不划算（当前已超最优止损 B*，应放弃等返还）"
        if cv <= 0.22 and (current_bid <= 0 or current_bid <= optimal_cap * 0.78):
            return f"提前抢拍：✅ 值得考虑（分布已收敛 CV={cv:.2f}，信息优势明显）"
        if jackpot_4m_prob >= 0.30 and unknown_ratio <= 0.40:
            return f"提前抢拍：⚡ 可博高赔率（400w头奖概率 {jackpot_4m_prob*100:.0f}%，防对手抢先）"
        return f"提前抢拍：⏳ 暂不建议（未知块 {unknown_ratio*100:.0f}% / 波动 CV={cv:.2f}，先补线索降低信息差）"

    @staticmethod
    def _recommend_action(
        current_bid: float,
        optimal_cap: float,
        p25: float,
        p50: float,
        mean_val: float,
        marginal_win_prob: float,
        estimated_rebate: float,
        jackpot_4m_prob: float,
        assassin_z_prob: float,
        has_risk: bool,
    ) -> Tuple[str, str]:
        jp_tag = f" | 400w头奖概率 {jackpot_4m_prob*100:.0f}%" if jackpot_4m_prob >= 0.15 else ""
        if current_bid <= 0:
            return (
                f"1.25×博弈最优止损上限 B* = {optimal_cap/10000:.1f}万（保险P25 {p25/10000:.1f}万）{jp_tag}",
                "BUY",
            )

        if current_bid <= min(p25, optimal_cap * 0.85):
            return (
                f"强推跟拍/抢拍：远低于最优止损 B*({optimal_cap/10000:.1f}万)，盈利概率 {marginal_win_prob*100:.0f}%{jp_tag}",
                "BUY",
            )
        if current_bid <= optimal_cap:
            trap_hint = f"（注意 Z刺客概率 {assassin_z_prob*100:.0f}%）" if assassin_z_prob >= 0.35 else ""
            return (
                f"可压哨跟拍：仍在最优止损 B*({optimal_cap/10000:.1f}万) 内，留弹药末秒出手{trap_hint}",
                "CAUTION",
            )
        return (
            f"果断弃标吃25%分红：已超最优止损 B*({optimal_cap/10000:.1f}万)，预估返还 ~{estimated_rebate/10000:.1f}万",
            "PASS",
        )
