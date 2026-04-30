"""Data quality checks per discovery group.

These don't *fix* data — they tag groups so the pipeline can decide whether
to trust them. The data_trust scoring layer consumes these flags."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Iterable


@dataclass
class GroupQuality:
    sport: str
    market_family: str
    sample_size: int
    n_events: int
    n_bookmakers: int
    pct_with_results: float
    pct_with_opening: float
    pct_with_closing: float
    avg_snapshots_per_event: float


def assess_groups(conn: sqlite3.Connection) -> list[GroupQuality]:
    """Per (sport, market_family) summary. Each component query keeps its own
    aggregation grain so JOIN fan-out doesn't inflate counts."""

    base_rows = conn.execute(
        """
        SELECT e.sport AS sport, mt.market_family AS family,
               COUNT(DISTINCT e.event_id) AS n_events,
               COUNT(DISTINCT b.bookmaker_id) AS n_books
        FROM events e
        JOIN markets m ON m.event_id = e.event_id
        JOIN market_types mt ON mt.market_type_id = m.market_type_id
        LEFT JOIN odds_snapshots s ON s.market_id = m.market_id
        LEFT JOIN bookmakers b ON b.bookmaker_id = s.bookmaker_id
        GROUP BY e.sport, mt.market_family
        """
    ).fetchall()

    snap_rows = {
        (r["sport"], r["family"]): (int(r["total_snaps"] or 0), int(r["distinct_markets"] or 0))
        for r in conn.execute(
            """
            SELECT e.sport AS sport, mt.market_family AS family,
                   COUNT(s.snapshot_id) AS total_snaps,
                   COUNT(DISTINCT m.market_id) AS distinct_markets
            FROM events e
            JOIN markets m ON m.event_id = e.event_id
            JOIN market_types mt ON mt.market_type_id = m.market_type_id
            JOIN odds_snapshots s ON s.market_id = m.market_id
            GROUP BY e.sport, mt.market_family
            """
        ).fetchall()
    }

    results_rows = {
        (r["sport"], r["family"]): int(r["n_with_results"] or 0)
        for r in conn.execute(
            """
            SELECT e.sport AS sport, mt.market_family AS family,
                   COUNT(DISTINCT e.event_id) AS n_with_results
            FROM events e
            JOIN markets m ON m.event_id = e.event_id
            JOIN market_types mt ON mt.market_type_id = m.market_type_id
            JOIN results r ON r.event_id = e.event_id
            GROUP BY e.sport, mt.market_family
            """
        ).fetchall()
    }

    out: list[GroupQuality] = []
    for r in base_rows:
        sport = r["sport"]
        family = r["family"]
        n_events = int(r["n_events"] or 0)
        total_snaps, n_markets = snap_rows.get((sport, family), (0, 0))
        n_with_results = results_rows.get((sport, family), 0)
        out.append(GroupQuality(
            sport=sport,
            market_family=family,
            sample_size=n_events,
            n_events=n_events,
            n_bookmakers=int(r["n_books"] or 0),
            pct_with_results=(n_with_results / n_events) if n_events else 0.0,
            pct_with_opening=(_count_with_flag(conn, sport, family, "is_opening") / n_events) if n_events else 0.0,
            pct_with_closing=(_count_with_flag(conn, sport, family, "is_closing") / n_events) if n_events else 0.0,
            avg_snapshots_per_event=(total_snaps / n_events) if n_events else 0.0,
        ))
    return out


def _count_with_flag(conn: sqlite3.Connection, sport: str, family: str, flag: str) -> int:
    row = conn.execute(
        f"""
        SELECT COUNT(DISTINCT e.event_id) AS n
        FROM events e
        JOIN markets m ON m.event_id = e.event_id
        JOIN market_types mt ON mt.market_type_id = m.market_type_id
        JOIN odds_snapshots s ON s.market_id = m.market_id AND s.{flag} = 1
        WHERE e.sport = ? AND mt.market_family = ?
        """,
        (sport, family),
    ).fetchone()
    return int(row["n"] or 0) if row else 0
