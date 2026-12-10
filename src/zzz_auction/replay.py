"""Structured per-match JSON replay logger (lightweight, no large screenshots)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .models import BoardBlock, ClueConstraints, Rarity, ValuationResult, Venue


class MatchReplayStore:
    """Stores lightweight JSON replay snapshots under user_data/replays/YYYYMMDD/."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def save_replay(
        self,
        venue: Venue,
        character: str,
        grid: Sequence[Sequence[Rarity]],
        blocks: Sequence[BoardBlock],
        constraints: ClueConstraints,
        result: Optional[ValuationResult],
        actual_value: Optional[float] = None,
        outcome: str = "SNAPSHOT",
    ) -> Path:
        now = datetime.now()
        day_dir = self.base_dir / now.strftime("%Y%m%d")
        day_dir.mkdir(parents=True, exist_ok=True)
        out_path = day_dir / f"{now.strftime('%H%M%S')}_{venue.value}.json"

        tile_counts: Dict[str, int] = {r.value: 0 for r in Rarity.item_rarities()}
        for row in grid:
            for cell in row:
                if cell.value in tile_counts:
                    tile_counts[cell.value] += 1

        payload: Dict[str, Any] = {
            "schema_version": 1,
            "timestamp": now.isoformat(timespec="seconds"),
            "venue": venue.value,
            "character": character,
            "outcome": outcome,
            "actual_value": actual_value,
            "tile_counts": tile_counts,
            "grid": [[c.value for c in row] for row in grid],
            "blocks": [
                {
                    "id": b.block_id,
                    "row": b.row,
                    "col": b.col,
                    "width": b.width,
                    "height": b.height,
                    "rarity": b.rarity.value,
                    "exact_price": b.exact_price,
                }
                for b in blocks
            ],
            "clues_raw": list(constraints.raw_texts),
            "valuation": {
                "optimal_bid_cap": result.optimal_bid_cap,
                "p25": result.p25,
                "p50": result.p50,
                "p90": result.p90,
                "current_bid": result.current_bid,
                "clue_cost": result.clue_cost,
                "recommendation": result.recommendation,
            }
            if result is not None
            else None,
        }
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return out_path

    def list_replays(self, limit: int = 50) -> List[Path]:
        files = sorted(self.base_dir.rglob("*.json"), reverse=True)
        return files[:limit]

    def load_replay(self, path: Path) -> Dict[str, Any]:
        return json.loads(path.read_text(encoding="utf-8"))

    def collect_tile_counts_for_venue(self, venue: Venue) -> List[Dict[Rarity, int]]:
        collected: List[Dict[Rarity, int]] = []
        for fp in self.list_replays(limit=500):
            try:
                data = self.load_replay(fp)
                if data.get("venue") != venue.value:
                    continue
                tc = data.get("tile_counts", {})
                parsed = {Rarity(k): int(v) for k, v in tc.items() if k in ("C", "B", "A", "S", "Z")}
                if sum(parsed.values()) > 0:
                    collected.append(parsed)
            except Exception:
                continue
        return collected
