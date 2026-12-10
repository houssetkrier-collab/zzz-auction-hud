"""Constrained Monte Carlo valuation & bidding decision engine."""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .catalog import ItemCatalog
from .models import (
    BoardBlock,
    ClueConstraints,
    Rarity,
    RiskFlag,
    ValuationResult,
    Venue,
)


class ValuationEngine:
    """Computes constrained value distributions, profit probabilities, and bid advice."""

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
                recommendation="盘面暂无有效藏品块，请先识图或点选棋盘格子",
                recommendation_level="CAUTION",
                risk_flags=[],
                notes=["未检测到藏品轮廓"],
            )

        rng = np.random.default_rng(self._seed)
        venue_cfg = self.catalog.get_venue(venue)
        notes: List[str] = []

        # Precompute per-block per-rarity candidate price sampling tables
        block_tables = self._build_sampling_tables(active_blocks, venue)

        # Sample total board values with exact-slot rarity assignment
        totals, rarity_counts_matrix = self._sample_batch(
            active_blocks=active_blocks,
            block_tables=block_tables,
            venue_priors=venue_cfg.rarity_priors,
            constraints=constraints,
            num_samples=num_samples,
            rng=rng,
            notes=notes,
        )

        mask = self._filter_mask(totals, rarity_counts_matrix, len(active_blocks), constraints)
        accepted = totals[mask]
        used_fallback = False

        # Adaptive second pass if tight constraints yield too few samples
        if accepted.size < 250 and (
            constraints.ref_min is not None
            or constraints.ref_max is not None
            or constraints.min_rarity_counts
            or constraints.max_rarity_counts
            or constraints.avg_price_range is not None
        ):
            extra_totals, extra_counts = self._sample_batch(
                active_blocks=active_blocks,
                block_tables=block_tables,
                venue_priors=venue_cfg.rarity_priors,
                constraints=constraints,
                num_samples=num_samples * 3,
                rng=rng,
                notes=[],
            )
            extra_mask = self._filter_mask(
                extra_totals, extra_counts, len(active_blocks), constraints
            )
            accepted = np.concatenate([accepted, extra_totals[extra_mask]])
            total_drawn = num_samples * 4
        else:
            total_drawn = num_samples

        if accepted.size < 30:
            used_fallback = True
            # Soft fallback: clip or weight closest samples to reference range
            if constraints.ref_min is not None or constraints.ref_max is not None:
                lo = constraints.ref_min if constraints.ref_min is not None else -np.inf
                hi = constraints.ref_max if constraints.ref_max is not None else np.inf
                dist = np.maximum(0.0, lo - totals) + np.maximum(0.0, totals - hi)
                keep_idx = np.argsort(dist)[: max(200, num_samples // 20)]
                accepted = totals[keep_idx]
                notes.append("参考估值或线索与当前盘面存在偏差，已切换最近似样本软拟合")
            else:
                accepted = totals
                notes.append("约束过紧，已回退到无筛选先验分布")

        # Quantiles & moments
        q10, q25, q50, q625, q75, q90 = np.percentile(accepted, [10, 25, 50, 62.5, 75, 90])
        mean_val = float(np.mean(accepted))
        std_val = float(np.std(accepted))
        min_val = float(np.min(accepted))
        max_val = float(np.max(accepted))

        # Profit & risk analysis
        total_outlay = max(0.0, current_bid) + max(0.0, clue_cost)
        net_samples = accepted - total_outlay
        profit_prob = float(np.mean(net_samples > 0.0)) if current_bid > 0 else 1.0
        marginal_win_prob = float(np.mean(accepted > current_bid)) if current_bid > 0 else 1.0
        expected_net = float(np.mean(net_samples))
        worst_k = max(1, int(0.10 * net_samples.size))
        cvar_10_net = float(np.mean(np.partition(net_samples, worst_k - 1)[:worst_k]))

        # Estimated overbid rebate if player passes while bid exceeds true value
        if current_bid > 0:
            overbid_excess = np.maximum(0.0, current_bid - accepted)
            estimated_rebate = float(np.mean(overbid_excess) * venue_cfg.overbid_rebate_rate)
        else:
            estimated_rebate = 0.0

        risk_flags = self._detect_risk_flags(active_blocks, venue)
        rec_text, rec_level = self._recommend_action(
            current_bid=current_bid,
            clue_cost=clue_cost,
            p25=float(q25),
            p50=float(q50),
            p62_5=float(q625),
            mean_val=mean_val,
            marginal_win_prob=marginal_win_prob,
            estimated_rebate=estimated_rebate,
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
            recommendation=rec_text,
            recommendation_level=rec_level,
            risk_flags=risk_flags,
            notes=notes,
        )

    def _build_sampling_tables(
        self,
        blocks: Sequence[BoardBlock],
        venue: Venue,
    ) -> List[Dict[Rarity, Tuple[np.ndarray, np.ndarray, np.ndarray]]]:
        """For each block and rarity, precompute (weights_probs, low_arr, high_arr)."""
        tables: List[Dict[Rarity, Tuple[np.ndarray, np.ndarray, np.ndarray]]] = []
        for blk in blocks:
            blk_map: Dict[Rarity, Tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
            rarities = [blk.rarity] if blk.rarity in Rarity.item_rarities() else list(Rarity.item_rarities())
            for r in rarities:
                cands = self.catalog.candidates_for(
                    rarity=r,
                    width=blk.width,
                    height=blk.height,
                    category=blk.category,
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
        venue_priors: Dict[Rarity, float],
        constraints: ClueConstraints,
        num_samples: int,
        rng: np.random.Generator,
        notes: List[str],
    ) -> Tuple[np.ndarray, np.ndarray]:
        item_rarities = Rarity.item_rarities()
        rarity_to_idx = {r: i for i, r in enumerate(item_rarities)}
        n_blocks = len(active_blocks)

        # Assign rarities matrix: shape (num_samples, n_blocks) of rarity indices 0..4
        assigned = np.empty((num_samples, n_blocks), dtype=np.int8)
        known_counts = {r: 0 for r in item_rarities}
        unknown_indices: List[int] = []

        for idx, blk in enumerate(active_blocks):
            if blk.rarity in rarity_to_idx:
                r_idx = rarity_to_idx[blk.rarity]
                assigned[:, idx] = r_idx
                known_counts[blk.rarity] += 1
            else:
                unknown_indices.append(idx)

        n_unk = len(unknown_indices)
        if n_unk > 0:
            # Determine exact remaining rarity slots required among unknown blocks
            mandatory_slots: List[int] = []
            excluded_from_free: set[Rarity] = set()
            for r, exact_total in constraints.exact_rarity_counts.items():
                if r not in rarity_to_idx:
                    continue
                rem = exact_total - known_counts[r]
                if rem < 0:
                    notes.append(f"线索要求 {r.value} 级={exact_total}，但盘面已识别出 {known_counts[r]} 个")
                    excluded_from_free.add(r)
                else:
                    mandatory_slots.extend([rarity_to_idx[r]] * rem)
                    excluded_from_free.add(r)

            for r, max_total in constraints.max_rarity_counts.items():
                if r in rarity_to_idx and known_counts[r] >= max_total:
                    excluded_from_free.add(r)

            if len(mandatory_slots) > n_unk:
                notes.append("精确线索所需数量超过未知块数量，已按比例截断")
                mandatory_slots = mandatory_slots[:n_unk]

            # Build free-slot prior weights excluding rarities that already hit exact quota
            free_rarities = [r for r in item_rarities if r not in excluded_from_free]
            if not free_rarities:
                free_rarities = list(item_rarities)
            free_indices = np.array([rarity_to_idx[r] for r in free_rarities], dtype=np.int8)
            free_probs = np.array([venue_priors.get(r, 0.05) for r in free_rarities], dtype=np.float64)
            free_probs /= free_probs.sum()

            unk_matrix = np.empty((num_samples, n_unk), dtype=np.int8)
            n_mandatory = len(mandatory_slots)
            n_free = n_unk - n_mandatory
            if n_mandatory > 0:
                unk_matrix[:, :n_mandatory] = np.array(mandatory_slots, dtype=np.int8)[None, :]
            if n_free > 0:
                unk_matrix[:, n_mandatory:] = rng.choice(
                    free_indices, size=(num_samples, n_free), p=free_probs
                )

            # Random permutation per row so mandatory rarities spread uniformly across unknown blocks
            if n_mandatory > 0 and n_unk > 1:
                keys = rng.random((num_samples, n_unk))
                perm = np.argsort(keys, axis=1)
                unk_matrix = np.take_along_axis(unk_matrix, perm, axis=1)

            for local_i, blk_idx in enumerate(unknown_indices):
                assigned[:, blk_idx] = unk_matrix[:, local_i]

        # Sample prices block by block (vectorized)
        totals = np.zeros(num_samples, dtype=np.float64)
        for blk_idx, blk in enumerate(active_blocks):
            if blk.exact_price is not None and blk.exact_price > 0:
                totals += float(blk.exact_price)
                continue

            blk_r_col = assigned[:, blk_idx]
            blk_prices = np.empty(num_samples, dtype=np.float64)
            for r, (weights, lows, highs) in block_tables[blk_idx].items():
                r_code = rarity_to_idx[r]
                positions = np.flatnonzero(blk_r_col == r_code)
                if positions.size == 0:
                    continue
                chosen = rng.choice(len(weights), size=positions.size, p=weights)
                # Use Beta(2, 2) centered distribution within [lo, hi] for realistic price concentration
                u = rng.beta(2.0, 2.0, size=positions.size)
                blk_prices[positions] = lows[chosen] + u * (highs[chosen] - lows[chosen])
            totals += blk_prices

        # Compute rarity counts matrix: shape (num_samples, 5)
        counts_mat = np.zeros((num_samples, len(item_rarities)), dtype=np.int16)
        for r_code in range(len(item_rarities)):
            counts_mat[:, r_code] = np.sum(assigned == r_code, axis=1)

        return totals, counts_mat

    @staticmethod
    def _filter_mask(
        totals: np.ndarray,
        counts_mat: np.ndarray,
        n_blocks: int,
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

        for r, min_c in constraints.min_rarity_counts.items():
            if r in rarity_to_idx:
                mask &= counts_mat[:, rarity_to_idx[r]] >= min_c

        for r, max_c in constraints.max_rarity_counts.items():
            if r in rarity_to_idx:
                mask &= counts_mat[:, rarity_to_idx[r]] <= max_c

        return mask

    def _detect_risk_flags(self, blocks: Sequence[BoardBlock], venue: Venue) -> List[RiskFlag]:
        flags: List[RiskFlag] = []
        for blk in blocks:
            if blk.exact_price is not None:
                continue
            if blk.rarity == Rarity.Z:
                cands = self.catalog.candidates_for(Rarity.Z, blk.width, blk.height, blk.category)
                lows = [self.catalog.calibrated_price_range(c, venue)[0] for c in cands]
                highs = [self.catalog.calibrated_price_range(c, venue)[1] for c in cands]
                lo, hi = min(lows), max(highs)
                spread = (hi - lo) / max(1.0, 0.5 * (hi + lo))
                if spread >= 0.85:
                    flags.append(
                        RiskFlag(
                            block_id=blk.block_id,
                            row=blk.row,
                            col=blk.col,
                            width=blk.width,
                            height=blk.height,
                            rarity=blk.rarity,
                            reason=f"Z级高方差块({blk.width}x{blk.height})，存在低价刺客区间",
                            volatility_score=round(spread, 2),
                        )
                    )
            elif blk.rarity == Rarity.UNKNOWN and blk.area >= 4:
                flags.append(
                    RiskFlag(
                        block_id=blk.block_id,
                        row=blk.row,
                        col=blk.col,
                        width=blk.width,
                        height=blk.height,
                        rarity=blk.rarity,
                        reason=f"大轮廓未揭露({blk.width}x{blk.height})，建议优先补线索",
                        volatility_score=0.75,
                    )
                )
        return flags

    @staticmethod
    def _recommend_action(
        current_bid: float,
        clue_cost: float,
        p25: float,
        p50: float,
        p62_5: float,
        mean_val: float,
        marginal_win_prob: float,
        estimated_rebate: float,
        has_risk: bool,
    ) -> Tuple[str, str]:
        if current_bid <= 0:
            return (
                f"参考安全出价上限 {p25:,.0f}（预期中位 {p50:,.0f}）",
                "BUY",
            )

        marginal_ev = mean_val - current_bid
        if current_bid <= p25 and marginal_ev > estimated_rebate:
            return (
                f"强推跟拍/抢拍：边际盈利概率 {marginal_win_prob*100:.0f}%，低于保险线 P25",
                "BUY",
            )
        if current_bid <= p50 and marginal_ev > estimated_rebate:
            risk_hint = "（注意盘面有高方差雷区）" if has_risk else ""
            return (
                f"可谨慎跟拍：接近预期中位，盈利概率 {marginal_win_prob*100:.0f}%{risk_hint}",
                "CAUTION",
            )
        if current_bid <= p62_5 and marginal_ev > 0:
            return (
                f"高风险博弈区：仅建议在手握关键信息差时压秒偷鸡，否则停手",
                "CAUTION",
            )
        return (
            f"建议停手吃返还：当前叫价已超预期（估测超价返还 ~{estimated_rebate:,.0f}）",
            "PASS",
        )
