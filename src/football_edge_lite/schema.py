"""Lightweight dataclasses used in-memory. The persistent schema lives in
``storage.py`` (SQLite). These are convenience containers for ingest code."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Sport:
    name: str


@dataclass
class League:
    sport: str
    country: str
    name: str
    tier: str = "unknown"


@dataclass
class MarketType:
    sport: str
    market_family: str          # moneyline | totals | spread | asian_handicap | player_prop | team_prop | corners | cards | period | set | exotic
    market_name: str
    period: str = "match"       # match | 1H | 2H | Q1 | set1 ...
    participant_scope: str = "match"  # match | team | player | set | quarter | half | period
    is_main_market: bool = False
    is_derivative_market: bool = False
    notes: str = ""


@dataclass
class Bookmaker:
    name: str
    tier: str = "soft"          # sharp | exchange | soft


@dataclass
class Event:
    sport: str
    league: str
    country: str
    scheduled_at: datetime
    home: str
    away: str
    external_id: Optional[str] = None


@dataclass
class Market:
    event_external_id: str
    market_family: str
    market_name: str
    period: str
    participant_scope: str
    line: Optional[float]       # None for moneyline
    sides: tuple[str, ...]      # e.g. ("home","draw","away") or ("over","under")


@dataclass
class OddsSnapshot:
    event_external_id: str
    market_family: str
    market_name: str
    line: Optional[float]
    period: str
    bookmaker: str
    captured_at: datetime
    side: str
    price: float                # decimal odds


@dataclass
class Result:
    event_external_id: str
    score_home: Optional[float] = None
    score_away: Optional[float] = None
    extras: dict = field(default_factory=dict)  # e.g. {"corners": 11, "cards": 4, "1H_total":1, "set1_winner":"home"}


# Useful enums-as-strings (kept open by spec)
DISCOVERY_STATUSES = (
    "rejected_insufficient_data",
    "rejected_too_efficient",
    "rejected_too_noisy",
    "rejected_overfit_risk",
    "promising_research",
    "ready_for_shadow",
    "frozen_candidate",
)
