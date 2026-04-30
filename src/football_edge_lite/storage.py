"""SQLite-backed storage layer.

The schema is intentionally flexible: every fact (event, market, snapshot,
result) is stored generically so that any sport / market family can be
ingested without changing the DDL. Heavy normalization is left to
``normalize.canonical``."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

DDL = """
CREATE TABLE IF NOT EXISTS sports (
    sport_id   INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS leagues (
    league_id  INTEGER PRIMARY KEY,
    sport      TEXT NOT NULL,
    country    TEXT NOT NULL,
    name       TEXT NOT NULL,
    tier       TEXT NOT NULL DEFAULT 'unknown',
    UNIQUE (sport, country, name)
);

CREATE TABLE IF NOT EXISTS bookmakers (
    bookmaker_id INTEGER PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    tier         TEXT NOT NULL DEFAULT 'soft'
);

CREATE TABLE IF NOT EXISTS market_types (
    market_type_id      INTEGER PRIMARY KEY,
    sport               TEXT NOT NULL,
    market_family       TEXT NOT NULL,
    market_name         TEXT NOT NULL,
    period              TEXT NOT NULL DEFAULT 'match',
    participant_scope   TEXT NOT NULL DEFAULT 'match',
    is_main_market      INTEGER NOT NULL DEFAULT 0,
    is_derivative_market INTEGER NOT NULL DEFAULT 0,
    notes               TEXT,
    UNIQUE (sport, market_family, market_name, period, participant_scope)
);

CREATE TABLE IF NOT EXISTS events (
    event_id      INTEGER PRIMARY KEY,
    external_id   TEXT NOT NULL UNIQUE,
    sport         TEXT NOT NULL,
    country       TEXT NOT NULL,
    league        TEXT NOT NULL,
    scheduled_at  TEXT NOT NULL,
    home          TEXT NOT NULL,
    away          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_events_sport_league
    ON events(sport, country, league);
CREATE INDEX IF NOT EXISTS ix_events_scheduled
    ON events(scheduled_at);

CREATE TABLE IF NOT EXISTS markets (
    market_id          INTEGER PRIMARY KEY,
    event_id           INTEGER NOT NULL REFERENCES events(event_id),
    market_type_id     INTEGER NOT NULL REFERENCES market_types(market_type_id),
    line               REAL,
    line_bucket        TEXT,
    UNIQUE (event_id, market_type_id, line)
);

CREATE INDEX IF NOT EXISTS ix_markets_event ON markets(event_id);
CREATE INDEX IF NOT EXISTS ix_markets_type  ON markets(market_type_id);

CREATE TABLE IF NOT EXISTS odds_snapshots (
    snapshot_id   INTEGER PRIMARY KEY,
    market_id     INTEGER NOT NULL REFERENCES markets(market_id),
    bookmaker_id  INTEGER NOT NULL REFERENCES bookmakers(bookmaker_id),
    captured_at   TEXT NOT NULL,
    side          TEXT NOT NULL,
    price         REAL NOT NULL,
    is_opening    INTEGER NOT NULL DEFAULT 0,
    is_closing    INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS ix_snap_market_time
    ON odds_snapshots(market_id, captured_at);
CREATE INDEX IF NOT EXISTS ix_snap_book
    ON odds_snapshots(bookmaker_id);

CREATE TABLE IF NOT EXISTS results (
    event_id      INTEGER PRIMARY KEY REFERENCES events(event_id),
    score_home    REAL,
    score_away    REAL,
    extras_json   TEXT
);

CREATE TABLE IF NOT EXISTS discovery_groups (
    discovery_group_id      INTEGER PRIMARY KEY,
    sport                   TEXT NOT NULL,
    country                 TEXT,
    league                  TEXT,
    market_family           TEXT NOT NULL,
    market_type             TEXT NOT NULL,
    line_bucket             TEXT,
    period                  TEXT,
    bookmaker_group         TEXT,
    sample_size             INTEGER NOT NULL DEFAULT 0,
    data_quality_score      REAL,
    liquidity_proxy_score   REAL,
    efficiency_score        REAL,
    clv_score               REAL,
    roi_score               REAL,
    robustness_score        REAL,
    overfit_risk_score      REAL,
    final_opportunity_score REAL,
    status                  TEXT NOT NULL DEFAULT 'promising_research',
    notes                   TEXT,
    UNIQUE (sport, country, league, market_family, market_type, line_bucket, period, bookmaker_group)
);

CREATE TABLE IF NOT EXISTS hypotheses (
    hypothesis_id     INTEGER PRIMARY KEY,
    discovery_group_id INTEGER NOT NULL REFERENCES discovery_groups(discovery_group_id),
    family            TEXT NOT NULL,
    rule_json         TEXT NOT NULL,
    train_clv         REAL,
    train_roi         REAL,
    test_clv          REAL,
    test_roi          REAL,
    bets_train        INTEGER,
    bets_test         INTEGER,
    bootstrap_p       REAL,
    permutation_p     REAL,
    multiple_testing_p REAL,
    final_status      TEXT
);

CREATE TABLE IF NOT EXISTS bets (
    bet_id            INTEGER PRIMARY KEY,
    hypothesis_id     INTEGER REFERENCES hypotheses(hypothesis_id),
    event_id          INTEGER NOT NULL REFERENCES events(event_id),
    market_id         INTEGER NOT NULL REFERENCES markets(market_id),
    bookmaker_id      INTEGER NOT NULL REFERENCES bookmakers(bookmaker_id),
    side              TEXT NOT NULL,
    price_taken       REAL NOT NULL,
    price_close_fair  REAL,
    clv               REAL,
    pnl_units         REAL,
    captured_at       TEXT NOT NULL,
    minutes_to_event  REAL,
    in_sample         INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS frozen_candidates (
    candidate_id       INTEGER PRIMARY KEY,
    discovery_group_id INTEGER NOT NULL REFERENCES discovery_groups(discovery_group_id),
    hypothesis_id      INTEGER NOT NULL REFERENCES hypotheses(hypothesis_id),
    frozen_at          TEXT NOT NULL,
    rationale          TEXT,
    train_period       TEXT,
    test_period        TEXT,
    risks              TEXT
);
"""


def connect(db_path: str | os.PathLike[str]) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(DDL)
    conn.commit()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def upsert_sport(conn: sqlite3.Connection, name: str) -> int:
    cur = conn.execute("INSERT OR IGNORE INTO sports(name) VALUES (?)", (name,))
    if cur.lastrowid:
        return cur.lastrowid
    row = conn.execute("SELECT sport_id FROM sports WHERE name=?", (name,)).fetchone()
    return int(row["sport_id"])


def upsert_league(conn: sqlite3.Connection, sport: str, country: str, name: str, tier: str) -> int:
    conn.execute(
        "INSERT OR IGNORE INTO leagues(sport,country,name,tier) VALUES (?,?,?,?)",
        (sport, country, name, tier),
    )
    row = conn.execute(
        "SELECT league_id FROM leagues WHERE sport=? AND country=? AND name=?",
        (sport, country, name),
    ).fetchone()
    return int(row["league_id"])


def upsert_bookmaker(conn: sqlite3.Connection, name: str, tier: str) -> int:
    conn.execute("INSERT OR IGNORE INTO bookmakers(name,tier) VALUES (?,?)", (name, tier))
    row = conn.execute("SELECT bookmaker_id FROM bookmakers WHERE name=?", (name,)).fetchone()
    return int(row["bookmaker_id"])


def upsert_market_type(
    conn: sqlite3.Connection,
    sport: str,
    market_family: str,
    market_name: str,
    period: str,
    participant_scope: str,
    is_main_market: bool,
    is_derivative_market: bool,
    notes: str = "",
) -> int:
    conn.execute(
        """
        INSERT OR IGNORE INTO market_types
            (sport, market_family, market_name, period, participant_scope, is_main_market, is_derivative_market, notes)
        VALUES (?,?,?,?,?,?,?,?)
        """,
        (
            sport, market_family, market_name, period, participant_scope,
            int(is_main_market), int(is_derivative_market), notes,
        ),
    )
    row = conn.execute(
        """
        SELECT market_type_id FROM market_types
        WHERE sport=? AND market_family=? AND market_name=? AND period=? AND participant_scope=?
        """,
        (sport, market_family, market_name, period, participant_scope),
    ).fetchone()
    return int(row["market_type_id"])


def upsert_event(
    conn: sqlite3.Connection,
    external_id: str,
    sport: str,
    country: str,
    league: str,
    scheduled_at_iso: str,
    home: str,
    away: str,
) -> int:
    conn.execute(
        """
        INSERT OR IGNORE INTO events(external_id,sport,country,league,scheduled_at,home,away)
        VALUES (?,?,?,?,?,?,?)
        """,
        (external_id, sport, country, league, scheduled_at_iso, home, away),
    )
    row = conn.execute("SELECT event_id FROM events WHERE external_id=?", (external_id,)).fetchone()
    return int(row["event_id"])


def upsert_market(
    conn: sqlite3.Connection,
    event_id: int,
    market_type_id: int,
    line: float | None,
    line_bucket: str | None,
) -> int:
    # SQLite UNIQUE treats NULLs as distinct. Map None->-9999 in the unique key by checking manually.
    if line is None:
        row = conn.execute(
            "SELECT market_id FROM markets WHERE event_id=? AND market_type_id=? AND line IS NULL",
            (event_id, market_type_id),
        ).fetchone()
        if row:
            return int(row["market_id"])
    cur = conn.execute(
        "INSERT OR IGNORE INTO markets(event_id,market_type_id,line,line_bucket) VALUES (?,?,?,?)",
        (event_id, market_type_id, line, line_bucket),
    )
    if cur.lastrowid:
        return cur.lastrowid
    row = conn.execute(
        "SELECT market_id FROM markets WHERE event_id=? AND market_type_id=? AND COALESCE(line,-9999)=COALESCE(?,-9999)",
        (event_id, market_type_id, line),
    ).fetchone()
    return int(row["market_id"])


def insert_snapshots(conn: sqlite3.Connection, rows: Iterable[dict[str, Any]]) -> int:
    n = 0
    for r in rows:
        conn.execute(
            """
            INSERT INTO odds_snapshots
              (market_id,bookmaker_id,captured_at,side,price,is_opening,is_closing)
            VALUES (?,?,?,?,?,?,?)
            """,
            (
                r["market_id"], r["bookmaker_id"], r["captured_at"],
                r["side"], r["price"],
                int(r.get("is_opening", 0)), int(r.get("is_closing", 0)),
            ),
        )
        n += 1
    return n


def upsert_result(
    conn: sqlite3.Connection,
    event_id: int,
    score_home: float | None,
    score_away: float | None,
    extras_json: str | None,
) -> None:
    conn.execute(
        """
        INSERT INTO results(event_id,score_home,score_away,extras_json)
        VALUES (?,?,?,?)
        ON CONFLICT(event_id) DO UPDATE SET
            score_home=excluded.score_home,
            score_away=excluded.score_away,
            extras_json=excluded.extras_json
        """,
        (event_id, score_home, score_away, extras_json),
    )


def reset_database(db_path: str | os.PathLike[str]) -> None:
    p = Path(db_path)
    if p.exists():
        p.unlink()
    for sib in p.parent.glob(p.name + "-*"):  # WAL/SHM
        sib.unlink()
