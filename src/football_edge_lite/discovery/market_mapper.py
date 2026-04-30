"""Phase 1 — Market Mapping.

Walks the database, enumerates every (sport, country, league, market_family,
market_type, line_bucket, period, bookmaker_group) cell, and writes a row per
group into ``discovery_groups``. Also produces a small mapping report
(events per sport, snapshots per market, bookmakers per market, ...).
"""

from __future__ import annotations

import sqlite3
from typing import Any

from football_edge_lite import storage
from football_edge_lite.normalize.quality import assess_groups


def map_markets(conn: sqlite3.Connection) -> dict[str, Any]:
    storage.init_schema(conn)

    # Build groups by joining the relevant facts.
    rows = conn.execute(
        """
        SELECT
            e.sport, e.country, e.league,
            mt.market_family, mt.market_name, mt.period,
            m.line_bucket,
            CASE
                WHEN MAX(b.tier IN ('sharp','exchange')) = 1 AND MAX(b.tier='soft') = 1 THEN 'mixed'
                WHEN MAX(b.tier IN ('sharp','exchange')) = 1 THEN 'sharp_or_exchange'
                ELSE 'soft'
            END AS bookmaker_group,
            COUNT(DISTINCT e.event_id) AS sample_size,
            COUNT(DISTINCT b.bookmaker_id) AS n_books,
            COUNT(s.snapshot_id) AS n_snaps
        FROM events e
        JOIN markets m ON m.event_id = e.event_id
        JOIN market_types mt ON mt.market_type_id = m.market_type_id
        JOIN odds_snapshots s ON s.market_id = m.market_id
        JOIN bookmakers b ON b.bookmaker_id = s.bookmaker_id
        GROUP BY e.sport, e.country, e.league,
                 mt.market_family, mt.market_name, mt.period,
                 m.line_bucket
        """
    ).fetchall()

    n_groups = 0
    with storage.transaction(conn):
        for r in rows:
            conn.execute(
                """
                INSERT INTO discovery_groups
                    (sport, country, league, market_family, market_type,
                     line_bucket, period, bookmaker_group, sample_size, status)
                VALUES (?,?,?,?,?,?,?,?,?, 'promising_research')
                ON CONFLICT(sport, country, league, market_family, market_type, line_bucket, period, bookmaker_group)
                DO UPDATE SET sample_size = excluded.sample_size
                """,
                (
                    r["sport"], r["country"], r["league"],
                    r["market_family"], r["market_name"],
                    r["line_bucket"], r["period"], r["bookmaker_group"],
                    int(r["sample_size"] or 0),
                ),
            )
            n_groups += 1

    summary = {
        "n_groups": n_groups,
        "events_per_sport": _events_per_sport(conn),
        "markets_per_sport": _markets_per_sport(conn),
        "snapshots_per_market": _snapshots_per_market(conn),
        "bookmakers_per_market": _books_per_market(conn),
        "groups_quality": [q.__dict__ for q in assess_groups(conn)],
    }
    return summary


def _events_per_sport(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT sport, COUNT(*) AS n FROM events GROUP BY sport ORDER BY n DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def _markets_per_sport(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT mt.sport, mt.market_family, COUNT(DISTINCT m.market_id) AS n
        FROM market_types mt
        JOIN markets m ON m.market_type_id = mt.market_type_id
        GROUP BY mt.sport, mt.market_family
        ORDER BY mt.sport, n DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def _snapshots_per_market(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT mt.sport, mt.market_family,
               AVG(c) AS avg_per_market
        FROM (
            SELECT s.market_id, COUNT(*) AS c
            FROM odds_snapshots s GROUP BY s.market_id
        ) sc
        JOIN markets m ON m.market_id = sc.market_id
        JOIN market_types mt ON mt.market_type_id = m.market_type_id
        GROUP BY mt.sport, mt.market_family
        """
    ).fetchall()
    return [dict(r) for r in rows]


def _books_per_market(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT mt.sport, mt.market_family,
               AVG(c) AS avg_books
        FROM (
            SELECT s.market_id, COUNT(DISTINCT s.bookmaker_id) AS c
            FROM odds_snapshots s GROUP BY s.market_id
        ) sc
        JOIN markets m ON m.market_id = sc.market_id
        JOIN market_types mt ON mt.market_type_id = m.market_type_id
        GROUP BY mt.sport, mt.market_family
        """
    ).fetchall()
    return [dict(r) for r in rows]
