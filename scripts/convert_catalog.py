"""Convert external community JSON/CSV catalog tables into zzz-auction-hud clean numeric schema."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any, Dict, List


def normalize_entry(raw: Dict[str, Any], idx: int) -> Dict[str, Any]:
    rarity = str(raw.get("rarity") or raw.get("tier") or raw.get("品质") or "C").strip().upper()
    width = int(raw.get("width") or raw.get("w") or raw.get("宽") or 1)
    height = int(raw.get("height") or raw.get("h") or raw.get("高") or 1)
    if "shape" in raw and ("width" not in raw or "height" not in raw):
        parts = str(raw["shape"]).lower().replace("×", "x").split("x")
        if len(parts) == 2:
            width, height = int(parts[0]), int(parts[1])
    category = str(raw.get("category") or raw.get("type") or raw.get("品类") or "未知").strip()
    name = str(raw.get("name") or raw.get("名称") or f"{rarity}级·{category}({width}x{height})").strip()
    if "price" in raw or "价值" in raw:
        p = float(raw.get("price") or raw.get("价值"))
        p_min, p_max = p, p
    else:
        p_min = float(raw.get("price_min") or raw.get("min_price") or 0)
        p_max = float(raw.get("price_max") or raw.get("max_price") or p_min)
    return {
        "id": str(raw.get("id") or f"ext_{idx:03d}"),
        "name": name,
        "rarity": rarity,
        "width": max(1, width),
        "height": max(1, height),
        "category": category,
        "price_min": p_min,
        "price_max": max(p_min, p_max),
        "weight": float(raw.get("weight") or 1.0),
    }


def convert_file(src: Path, dst: Path) -> int:
    rows: List[Dict[str, Any]] = []
    if src.suffix.lower() == ".json":
        data = json.loads(src.read_text(encoding="utf-8"))
        items = data.get("items", data) if isinstance(data, dict) else data
        for i, entry in enumerate(items, start=1):
            rows.append(normalize_entry(entry, i))
    elif src.suffix.lower() == ".csv":
        with src.open("r", encoding="utf-8-sig", newline="") as f:
            for i, row in enumerate(csv.DictReader(f), start=1):
                rows.append(normalize_entry(row, i))
    else:
        raise ValueError(f"Unsupported input format: {src.suffix}")

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description="Convert external ZZZ catalog JSON/CSV to clean numeric schema.")
    ap.add_argument("input", type=Path, help="Input JSON or CSV file")
    ap.add_argument("-o", "--output", type=Path, required=True, help="Output normalized JSON file")
    args = ap.parse_args()
    n = convert_file(args.input, args.output)
    print(f"Converted {n} clean numeric items -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
