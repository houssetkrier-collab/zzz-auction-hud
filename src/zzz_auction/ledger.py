"""SQLite income ledger, post-match analytics, and CSV/JSON exporter."""

from __future__ import annotations

import csv
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterator, List, Optional

from .models import LedgerRecord


@dataclass
class LedgerSummary:
    total_matches: int
    won_matches: int
    pass_rebate_matches: int
    win_rate: float
    profitable_rate: float
    total_clue_cost: float
    total_bid_spent: float
    total_actual_value: float
    total_rebate: float
    total_net_profit: float
    avg_net_profit: float
    by_venue: Dict[str, Dict[str, float]]
    by_character: Dict[str, Dict[str, float]]


class IncomeLedger:
    """Persistent SQLite ledger tracking every Auction Tycoon match."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._session() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS matches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    venue TEXT NOT NULL,
                    character TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    clue_cost REAL NOT NULL DEFAULT 0,
                    bid_price REAL NOT NULL DEFAULT 0,
                    actual_value REAL NOT NULL DEFAULT 0,
                    rebate_received REAL NOT NULL DEFAULT 0,
                    net_profit REAL NOT NULL,
                    predicted_p50 REAL,
                    notes TEXT NOT NULL DEFAULT ''
                )
                """
            )

    def add_match(
        self,
        venue: str,
        outcome: str,
        clue_cost: float = 0.0,
        bid_price: float = 0.0,
        actual_value: float = 0.0,
        rebate_received: float = 0.0,
        character: str = "未指定",
        predicted_p50: Optional[float] = None,
        notes: str = "",
        timestamp: Optional[str] = None,
    ) -> LedgerRecord:
        outcome = outcome.upper()
        if outcome == "WON":
            net = float(actual_value) - float(bid_price) - float(clue_cost)
            rebate_received = 0.0
        elif outcome == "PASS_REBATE":
            net = float(rebate_received) - float(clue_cost)
            bid_price = 0.0
        else:
            outcome = "PASS_ZERO"
            net = -float(clue_cost)
            bid_price = 0.0
            rebate_received = 0.0

        ts = timestamp or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._session() as conn:
            cur = conn.execute(
                """
                INSERT INTO matches (
                    timestamp, venue, character, outcome,
                    clue_cost, bid_price, actual_value, rebate_received,
                    net_profit, predicted_p50, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    venue,
                    character.strip() or "未指定",
                    outcome,
                    float(clue_cost),
                    float(bid_price),
                    float(actual_value),
                    float(rebate_received),
                    net,
                    float(predicted_p50) if predicted_p50 is not None else None,
                    notes.strip(),
                ),
            )
            row_id = cur.lastrowid

        return LedgerRecord(
            id=row_id,
            timestamp=ts,
            venue=venue,
            character=character.strip() or "未指定",
            outcome=outcome,
            clue_cost=float(clue_cost),
            bid_price=float(bid_price),
            actual_value=float(actual_value),
            rebate_received=float(rebate_received),
            net_profit=net,
            predicted_p50=predicted_p50,
            notes=notes.strip(),
        )

    def list_matches(self, limit: int = 100) -> List[LedgerRecord]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM matches ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [
            LedgerRecord(
                id=r["id"],
                timestamp=r["timestamp"],
                venue=r["venue"],
                character=r["character"],
                outcome=r["outcome"],
                clue_cost=r["clue_cost"],
                bid_price=r["bid_price"],
                actual_value=r["actual_value"],
                rebate_received=r["rebate_received"],
                net_profit=r["net_profit"],
                predicted_p50=r["predicted_p50"],
                notes=r["notes"],
            )
            for r in rows
        ]

    def delete_match(self, match_id: int) -> bool:
        with self._session() as conn:
            cur = conn.execute("DELETE FROM matches WHERE id = ?", (int(match_id),))
            return cur.rowcount > 0

    def summarize(self) -> LedgerSummary:
        records = self.list_matches(limit=100000)
        n = len(records)
        if n == 0:
            return LedgerSummary(
                total_matches=0,
                won_matches=0,
                pass_rebate_matches=0,
                win_rate=0.0,
                profitable_rate=0.0,
                total_clue_cost=0.0,
                total_bid_spent=0.0,
                total_actual_value=0.0,
                total_rebate=0.0,
                total_net_profit=0.0,
                avg_net_profit=0.0,
                by_venue={},
                by_character={},
            )

        won = sum(1 for r in records if r.outcome == "WON")
        pass_reb = sum(1 for r in records if r.outcome == "PASS_REBATE")
        profitable = sum(1 for r in records if r.net_profit > 0)
        total_clue = sum(r.clue_cost for r in records)
        total_bid = sum(r.bid_price for r in records)
        total_val = sum(r.actual_value for r in records if r.outcome == "WON")
        total_reb = sum(r.rebate_received for r in records)
        total_net = sum(r.net_profit for r in records)

        by_venue: Dict[str, Dict[str, float]] = {}
        by_char: Dict[str, Dict[str, float]] = {}
        for r in records:
            v_slot = by_venue.setdefault(r.venue, {"matches": 0.0, "net_profit": 0.0, "wins": 0.0})
            v_slot["matches"] += 1.0
            v_slot["net_profit"] += r.net_profit
            if r.outcome == "WON":
                v_slot["wins"] += 1.0

            c_slot = by_char.setdefault(r.character, {"matches": 0.0, "net_profit": 0.0, "wins": 0.0})
            c_slot["matches"] += 1.0
            c_slot["net_profit"] += r.net_profit
            if r.outcome == "WON":
                c_slot["wins"] += 1.0

        for bucket in (by_venue, by_char):
            for stat in bucket.values():
                stat["avg_profit"] = stat["net_profit"] / max(1.0, stat["matches"])

        return LedgerSummary(
            total_matches=n,
            won_matches=won,
            pass_rebate_matches=pass_reb,
            win_rate=won / n,
            profitable_rate=profitable / n,
            total_clue_cost=total_clue,
            total_bid_spent=total_bid,
            total_actual_value=total_val,
            total_rebate=total_reb,
            total_net_profit=total_net,
            avg_net_profit=total_net / n,
            by_venue=by_venue,
            by_character=by_char,
        )

    def export_csv(self, output_path: Path) -> int:
        records = list(reversed(self.list_matches(limit=100000)))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "id",
            "timestamp",
            "venue",
            "character",
            "outcome",
            "clue_cost",
            "bid_price",
            "actual_value",
            "rebate_received",
            "net_profit",
            "predicted_p50",
            "notes",
        ]
        with output_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in records:
                writer.writerow(asdict(r))
        return len(records)

    def export_json(self, output_path: Path) -> int:
        records = list(reversed(self.list_matches(limit=100000)))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "summary": asdict(self.summarize()),
            "matches": [asdict(r) for r in records],
        }
        output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return len(records)
