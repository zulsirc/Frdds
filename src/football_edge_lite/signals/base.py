"""Base signal interface.

A signal *family* generates many parameterised hypotheses. Each hypothesis,
when run against a market's snapshot history, may emit zero or more
``SignalBet`` records. Bets are settled later by ``discovery.signal_discovery``
using the stored results.

Design notes
------------
* Signals MUST NOT look at any snapshot whose ``captured_at`` is at or after
  the closing snapshot. The ``BaseSignal.iter_pre_closing`` helper enforces
  this (anti-leakage).
* Signals MUST NOT inspect ``results`` — settlement is centralised.
"""

from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator


@dataclass
class SignalRule:
    family: str
    params: dict[str, Any]
    label: str

    def to_json(self) -> dict[str, Any]:
        return {"family": self.family, "params": self.params, "label": self.label}


@dataclass
class SignalBet:
    event_id: int
    market_id: int
    bookmaker_id: int
    side: str
    price_taken: float
    captured_at: str
    minutes_to_event: float | None
    rule_label: str


@dataclass
class SignalContext:
    """Pre-collected, anti-leakage view of a single market's history.

    Snapshots are sorted by captured_at ascending. ``closing_index`` is the
    index of the first snapshot flagged as closing — signals must use only
    rows with index < closing_index.
    """
    market_id: int
    event_id: int
    sport: str
    country: str
    league: str
    market_family: str
    market_type: str
    period: str
    line_bucket: str
    snapshots: list[dict]
    closing_index: int
    book_tier: dict[int, str]
    scheduled_at: str = ""

    def pre_closing(self) -> list[dict]:
        return self.snapshots[: self.closing_index]


class BaseSignal(ABC):
    family: str = "base"

    def __init__(self, params: dict[str, Any]):
        self.params = params

    @classmethod
    @abstractmethod
    def hypothesis_grid(cls, max_hypotheses: int = 20) -> list[SignalRule]:
        """Return a small parameter grid for this family."""
        raise NotImplementedError

    @abstractmethod
    def evaluate(self, ctx: SignalContext) -> list[SignalBet]:
        """Inspect a single market's history and emit zero or more bets."""
        raise NotImplementedError


def collect_contexts(conn: sqlite3.Connection) -> Iterator[SignalContext]:
    """Yield SignalContext objects for every market in storage."""
    book_tier_rows = conn.execute("SELECT bookmaker_id, tier FROM bookmakers").fetchall()
    book_tier = {int(r["bookmaker_id"]): r["tier"] for r in book_tier_rows}

    market_rows = conn.execute(
        """
        SELECT m.market_id, m.event_id, m.line_bucket,
               e.sport, e.country, e.league, e.scheduled_at,
               mt.market_family, mt.market_name AS market_type, mt.period
        FROM markets m
        JOIN events e ON e.event_id = m.event_id
        JOIN market_types mt ON mt.market_type_id = m.market_type_id
        ORDER BY m.market_id
        """
    ).fetchall()

    snap_rows_by_market: dict[int, list[dict]] = defaultdict(list)
    for r in conn.execute(
        """
        SELECT market_id, bookmaker_id, captured_at, side, price, is_opening, is_closing
        FROM odds_snapshots
        ORDER BY market_id, captured_at
        """
    ).fetchall():
        snap_rows_by_market[int(r["market_id"])].append(dict(r))

    for mr in market_rows:
        snaps = snap_rows_by_market.get(int(mr["market_id"]), [])
        if not snaps:
            continue
        # closing index = first row where is_closing=1
        closing_index = next(
            (i for i, s in enumerate(snaps) if s["is_closing"]), len(snaps)
        )
        yield SignalContext(
            market_id=int(mr["market_id"]),
            event_id=int(mr["event_id"]),
            sport=mr["sport"],
            country=mr["country"],
            league=mr["league"],
            market_family=mr["market_family"],
            market_type=mr["market_type"],
            period=mr["period"] or "match",
            line_bucket=mr["line_bucket"] or "none",
            snapshots=snaps,
            closing_index=closing_index,
            book_tier=book_tier,
            scheduled_at=mr["scheduled_at"],
        )
