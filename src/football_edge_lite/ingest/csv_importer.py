"""Generic CSV importer.

Expects 4 CSVs (any subset is fine) under ``ingest.csv.dir``:
    events.csv      — external_id,sport,country,league,scheduled_at,home,away
    market_types.csv — sport,market_family,market_name,period,participant_scope,is_main,is_derivative
    snapshots.csv   — event_external_id,sport,market_family,market_name,line,period,
                      participant_scope,bookmaker,bookmaker_tier,captured_at,side,price,
                      is_opening,is_closing
    results.csv     — event_external_id,score_home,score_away,extras_json

The schema is loose so any source can be normalized into the same files.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Mapping

from football_edge_lite import storage
from football_edge_lite.ingest.base import BaseImporter
from football_edge_lite.utils.odds import line_bucket


def _maybe_float(v: str) -> float | None:
    if v is None or str(v).strip() == "":
        return None
    try:
        return float(v)
    except ValueError:
        return None


class CSVImporter(BaseImporter):
    name = "csv"

    def run(self) -> dict[str, int]:
        cfg: Mapping[str, Any] = self.config.get("ingest", {}).get("csv", {}) or {}
        directory = Path(cfg.get("dir", "data/raw"))
        counts = {"events": 0, "market_types": 0, "snapshots": 0, "results": 0}
        if not directory.exists():
            return counts
        with storage.transaction(self.conn):
            counts["events"] += self._import_events(directory / "events.csv")
            counts["market_types"] += self._import_market_types(directory / "market_types.csv")
            counts["snapshots"] += self._import_snapshots(directory / "snapshots.csv")
            counts["results"] += self._import_results(directory / "results.csv")
        return counts

    def _import_events(self, p: Path) -> int:
        if not p.exists():
            return 0
        n = 0
        with p.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                storage.upsert_sport(self.conn, row["sport"])
                storage.upsert_league(
                    self.conn, row["sport"], row["country"], row["league"], row.get("tier", "unknown")
                )
                storage.upsert_event(
                    self.conn,
                    row["external_id"], row["sport"], row["country"], row["league"],
                    row["scheduled_at"], row["home"], row["away"],
                )
                n += 1
        return n

    def _import_market_types(self, p: Path) -> int:
        if not p.exists():
            return 0
        n = 0
        with p.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                storage.upsert_market_type(
                    self.conn,
                    sport=row["sport"],
                    market_family=row["market_family"],
                    market_name=row["market_name"],
                    period=row.get("period", "match"),
                    participant_scope=row.get("participant_scope", "match"),
                    is_main_market=str(row.get("is_main", "0")).lower() in ("1", "true", "yes"),
                    is_derivative_market=str(row.get("is_derivative", "0")).lower() in ("1", "true", "yes"),
                    notes=row.get("notes", ""),
                )
                n += 1
        return n

    def _import_snapshots(self, p: Path) -> int:
        if not p.exists():
            return 0
        n = 0
        with p.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                book_id = storage.upsert_bookmaker(
                    self.conn, row["bookmaker"], row.get("bookmaker_tier", "soft")
                )
                ev_row = self.conn.execute(
                    "SELECT event_id, sport FROM events WHERE external_id=?",
                    (row["event_external_id"],),
                ).fetchone()
                if not ev_row:
                    continue
                mt_id = storage.upsert_market_type(
                    self.conn,
                    sport=ev_row["sport"],
                    market_family=row["market_family"],
                    market_name=row["market_name"],
                    period=row.get("period", "match"),
                    participant_scope=row.get("participant_scope", "match"),
                    is_main_market=False, is_derivative_market=False,
                )
                line = _maybe_float(row.get("line", ""))
                m_id = storage.upsert_market(
                    self.conn, ev_row["event_id"], mt_id, line, line_bucket(line)
                )
                storage.insert_snapshots(self.conn, [{
                    "market_id": m_id,
                    "bookmaker_id": book_id,
                    "captured_at": row["captured_at"],
                    "side": row["side"],
                    "price": float(row["price"]),
                    "is_opening": str(row.get("is_opening", "0")).lower() in ("1", "true", "yes"),
                    "is_closing": str(row.get("is_closing", "0")).lower() in ("1", "true", "yes"),
                }])
                n += 1
        return n

    def _import_results(self, p: Path) -> int:
        if not p.exists():
            return 0
        n = 0
        with p.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                ev_row = self.conn.execute(
                    "SELECT event_id FROM events WHERE external_id=?",
                    (row["event_external_id"],),
                ).fetchone()
                if not ev_row:
                    continue
                extras = row.get("extras_json", "")
                if extras:
                    try:
                        json.loads(extras)
                    except json.JSONDecodeError:
                        extras = ""
                storage.upsert_result(
                    self.conn,
                    ev_row["event_id"],
                    _maybe_float(row.get("score_home", "")),
                    _maybe_float(row.get("score_away", "")),
                    extras or None,
                )
                n += 1
        return n
