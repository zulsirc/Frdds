"""Generic odds utilities — sport- and market-agnostic."""

from __future__ import annotations

from typing import Iterable, Mapping


def implied_prob(decimal_odds: float) -> float:
    if decimal_odds is None or decimal_odds <= 1.0:
        return float("nan")
    return 1.0 / decimal_odds


def devig_proportional(prices: Mapping[str, float]) -> dict[str, float]:
    """Remove the bookmaker margin proportionally across all sides."""
    inv = {k: 1.0 / v for k, v in prices.items() if v and v > 1.0}
    s = sum(inv.values())
    if s <= 0:
        return {k: float("nan") for k in prices}
    return {k: inv.get(k, float("nan")) / s for k in prices}


def fair_price(prob: float) -> float:
    if prob is None or prob <= 0 or prob >= 1:
        return float("nan")
    return 1.0 / prob


def book_margin(prices: Iterable[float]) -> float:
    """Sum of inverse prices minus 1 — the overround."""
    inv = [1.0 / p for p in prices if p and p > 1.0]
    if not inv:
        return float("nan")
    return sum(inv) - 1.0


def consensus_fair_prob(prices_per_book: Iterable[Mapping[str, float]]) -> dict[str, float]:
    """Average devigged probabilities across bookmakers."""
    acc: dict[str, list[float]] = {}
    for bp in prices_per_book:
        fair = devig_proportional(bp)
        for side, p in fair.items():
            if p == p:  # not NaN
                acc.setdefault(side, []).append(p)
    return {side: (sum(v) / len(v) if v else float("nan")) for side, v in acc.items()}


def line_bucket(line: float | None) -> str:
    """Bucket a numeric line for grouping. Moneyline → 'none'."""
    if line is None:
        return "none"
    # quarter-step buckets are common in totals/AH
    return f"{line:+.2f}"
