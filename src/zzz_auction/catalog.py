"""341-item catalog loader, structural shape filtering, external importer, and Bayesian calibration."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .models import CatalogItem, Rarity, Venue


@dataclass
class VenueConfig:
    venue: Venue
    label: str
    rarity_priors: Dict[Rarity, float]
    price_scale: float
    overbid_rebate_rate: float
    bid_steps: Tuple[float, float] = (500000.0, 2000000.0)


class ItemCatalog:
    """Manages the 341-item catalog, structural shape rules, imports, and Bayesian calibration."""

    def __init__(
        self,
        items: Sequence[CatalogItem],
        venues: Dict[Venue, VenueConfig],
        learned_path: Optional[Path] = None,
    ) -> None:
        self.items: List[CatalogItem] = list(items)
        self.venues: Dict[Venue, VenueConfig] = dict(venues)
        self.learned_path = learned_path
        self._observations: Dict[str, Dict[str, float]] = {}
        if learned_path and learned_path.exists():
            self._load_learned(learned_path)

    @classmethod
    def load_default(
        cls,
        catalog_path: Optional[Path] = None,
        learned_path: Optional[Path] = None,
    ) -> "ItemCatalog":
        root = Path(__file__).resolve().parents[2]
        path = catalog_path or (root / "data" / "default_catalog.json")
        learned = learned_path or (root / "data" / "learned_priors.json")
        raw = json.loads(path.read_text(encoding="utf-8"))

        venues: Dict[Venue, VenueConfig] = {}
        for key, cfg in raw.get("venues", {}).items():
            v = Venue(key)
            priors = {Rarity(rk): float(rv) for rk, rv in cfg["rarity_priors"].items()}
            total = sum(priors.values()) or 1.0
            priors = {k: val / total for k, val in priors.items()}
            steps_raw = cfg.get("bid_steps", [500000, 2000000])
            steps = (float(steps_raw[0]), float(steps_raw[1])) if len(steps_raw) >= 2 else (500000.0, 2000000.0)
            venues[v] = VenueConfig(
                venue=v,
                label=str(cfg.get("label", key)),
                rarity_priors=priors,
                price_scale=float(cfg.get("price_scale", 1.0)),
                overbid_rebate_rate=float(cfg.get("overbid_rebate_rate", 0.25)),
                bid_steps=steps,
            )

        items = [cls._parse_item(entry) for entry in raw.get("items", [])]
        return cls(items=items, venues=venues, learned_path=learned)

    @staticmethod
    def _parse_item(entry: Dict) -> CatalogItem:
        rarity = Rarity(str(entry["rarity"]).upper())
        width = max(1, int(entry.get("width", 1)))
        height = max(1, int(entry.get("height", 1)))
        if "price" in entry and "price_min" not in entry:
            p = float(entry["price"])
            p_min, p_max = p, p
        else:
            p_min = float(entry["price_min"])
            p_max = float(entry.get("price_max", p_min))
        if p_max < p_min:
            p_min, p_max = p_max, p_min
        return CatalogItem(
            id=str(entry.get("id", f"{rarity.value}_{width}x{height}_{entry.get('name', 'item')}")),
            name=str(entry.get("name", "未命名藏品")),
            rarity=rarity,
            width=width,
            height=height,
            category=str(entry.get("category", "未知")),
            price_min=p_min,
            price_max=p_max,
            weight=max(0.01, float(entry.get("weight", 1.0))),
        )

    def import_external(self, file_path: Path, replace: bool = True) -> int:
        """Import an external JSON or CSV catalog file matching the open schema."""
        suffix = file_path.suffix.lower()
        imported: List[CatalogItem] = []

        if suffix == ".json":
            raw = json.loads(file_path.read_text(encoding="utf-8"))
            entries = raw.get("items", raw) if isinstance(raw, dict) else raw
            for entry in entries:
                imported.append(self._parse_item(entry))
        elif suffix == ".csv":
            with file_path.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    imported.append(self._parse_item(row))
        else:
            raise ValueError(f"Unsupported catalog format: {suffix} (use .json or .csv)")

        if not imported:
            raise ValueError("Imported catalog contains 0 valid items")

        if replace:
            self.items = imported
        else:
            existing_ids = {it.id for it in self.items}
            for it in imported:
                if it.id not in existing_ids:
                    self.items.append(it)
                    existing_ids.add(it.id)
        return len(imported)

    def get_venue(self, venue: Venue) -> VenueConfig:
        return self.venues[venue]

    def valid_rarities_for_shape(
        self,
        width: int,
        height: int,
        excluded_categories: Sequence[str] = (),
        allow_rotation: bool = True,
    ) -> Set[Rarity]:
        """Return rarities that structurally exist for (width, height) in the loaded catalog.

        Enforces real catalog structural invariants automatically (e.g., 3x4/4x3 are Z/S only,
        3x3 has zero Z-rank items in the 341-item catalog).
        """
        dims = {(width, height)}
        if allow_rotation:
            dims.add((height, width))
        excl = set(excluded_categories)
        found = {
            it.rarity
            for it in self.items
            if (it.width, it.height) in dims and it.category not in excl
        }
        return found if found else set(Rarity.item_rarities())

    def candidates_for(
        self,
        rarity: Rarity,
        width: int,
        height: int,
        category: Optional[str] = None,
        excluded_categories: Sequence[str] = (),
        allow_rotation: bool = True,
    ) -> List[CatalogItem]:
        """Return matching catalog candidates with graceful fallback."""
        dims = {(width, height)}
        if allow_rotation:
            dims.add((height, width))
        excl = set(excluded_categories)

        # 1) Exact rarity + shape (+ category) excluding banned categories
        exact = [
            it
            for it in self.items
            if it.rarity == rarity
            and (it.width, it.height) in dims
            and it.category not in excl
            and (category is None or it.category == category)
        ]
        if exact:
            return exact

        # 2) Exact rarity + shape (relax category filter)
        shape_only = [
            it
            for it in self.items
            if it.rarity == rarity and (it.width, it.height) in dims and it.category not in excl
        ]
        if shape_only:
            return shape_only

        # 3) Exact rarity + same area
        target_area = max(1, width * height)
        same_area = [
            it for it in self.items if it.rarity == rarity and it.area == target_area and it.category not in excl
        ]
        if same_area:
            return same_area

        # 4) Exact rarity + closest area
        by_rarity = [it for it in self.items if it.rarity == rarity and it.category not in excl]
        if not by_rarity:
            by_rarity = [it for it in self.items if it.rarity == rarity]
        if by_rarity:
            min_diff = min(abs(it.area - target_area) for it in by_rarity)
            return [it for it in by_rarity if abs(it.area - target_area) == min_diff]

        return list(self.items)

    def calibrated_price_range(
        self,
        item: CatalogItem,
        venue: Venue,
        prior_strength: float = 5.0,
    ) -> Tuple[float, float]:
        """Compute venue-scaled price bounds blended with empirical Bayes observations."""
        scale = self.venues[venue].price_scale
        base_min = item.price_min * scale
        base_max = item.price_max * scale
        base_mid = 0.5 * (base_min + base_max)

        obs = self._observations.get(self._obs_key(venue, item.rarity, item.area))
        if not obs or obs.get("count", 0) <= 0:
            return base_min, base_max

        n = obs["count"]
        obs_mean = obs["sum_price"] / n
        blended_mid = (prior_strength * base_mid + n * obs_mean) / (prior_strength + n)
        if base_max <= base_min + 1e-6:
            return max(100.0, blended_mid), max(100.0, blended_mid)

        ratio = blended_mid / base_mid if base_mid > 0 else 1.0
        half_span = 0.5 * (base_max - base_min) * ratio
        shrink = max(0.55, 1.0 / (1.0 + 0.05 * n))
        return max(100.0, blended_mid - half_span * shrink), max(200.0, blended_mid + half_span * shrink)

    def record_observation(
        self,
        venue: Venue,
        rarity: Rarity,
        area: int,
        observed_price: float,
        save: bool = True,
    ) -> None:
        if rarity not in Rarity.item_rarities() or observed_price <= 0:
            return
        key = self._obs_key(venue, rarity, max(1, area))
        slot = self._observations.setdefault(key, {"count": 0.0, "sum_price": 0.0, "sum_sq": 0.0})
        slot["count"] += 1.0
        slot["sum_price"] += float(observed_price)
        slot["sum_sq"] += float(observed_price) ** 2
        if save and self.learned_path is not None:
            self._save_learned(self.learned_path)

    def observation_count(self) -> int:
        return int(sum(slot.get("count", 0.0) for slot in self._observations.values()))

    @staticmethod
    def _obs_key(venue: Venue, rarity: Rarity, area: int) -> str:
        return f"{venue.value}|{rarity.value}|{area}"

    def _load_learned(self, path: Path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._observations = data.get("observations", {})
        except Exception:
            self._observations = {}

    def _save_learned(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema_version": 1, "observations": self._observations}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
