"""Canonical mapping helpers.

Many sources have inconsistent labels for sides ("Over"/"o"/"+"/"more"...).
This module provides loose mapping helpers we apply at read-time. Keeping
mapping at read-time avoids destroying raw evidence.
"""

from __future__ import annotations

SIDE_ALIASES = {
    "h": "home", "1": "home", "home": "home", "Home": "home", "HOME": "home",
    "a": "away", "2": "away", "away": "away", "Away": "away", "AWAY": "away",
    "x": "draw", "draw": "draw", "Draw": "draw", "DRAW": "draw", "tie": "draw",
    "o": "over", "over": "over", "Over": "over", "OVER": "over", ">": "over",
    "u": "under", "under": "under", "Under": "under", "UNDER": "under", "<": "under",
}


def canonical_side(side: str) -> str:
    if side is None:
        return "unknown"
    return SIDE_ALIASES.get(side, side.lower() if isinstance(side, str) else "unknown")


FAMILY_ALIASES = {
    "1x2": "moneyline",
    "h2h": "moneyline",
    "ml": "moneyline",
    "match_winner": "moneyline",
    "matchwinner": "moneyline",
    "ou": "totals",
    "total": "totals",
    "totals": "totals",
    "ah": "asian_handicap",
    "asian": "asian_handicap",
    "spread": "spread",
    "handicap": "spread",
    "corners": "corners",
    "cards": "cards",
    "shots": "shots",
    "player": "player_prop",
    "player_prop": "player_prop",
    "team_prop": "team_prop",
    "team": "team_prop",
}


def canonical_family(family: str) -> str:
    return FAMILY_ALIASES.get(family.lower() if isinstance(family, str) else "", family or "exotic")


def bookmaker_group(tier: str) -> str:
    if tier in ("sharp", "exchange"):
        return "sharp_or_exchange"
    return "soft"
