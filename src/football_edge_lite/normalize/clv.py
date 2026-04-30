"""Generic CLV computation.

CLV is intentionally market-agnostic: given a price taken at time t and the
fair (devigged) closing price for the same side at the same market, we
report::

    clv_ratio = price_taken / closing_fair_price - 1
    clv_log   = ln(price_taken / closing_fair_price)

Either is fine — we report the ratio because it composes cleanly into
"units of profit" comparisons.
"""

from __future__ import annotations

import math
import sqlite3
from typing import Optional

from football_edge_lite.utils.odds import devig_proportional, fair_price


def closing_fair_for_market(conn: sqlite3.Connection, market_id: int) -> dict[str, float]:
    """Return per-side fair closing prices using consensus across all books at the
    latest captured_at per book."""
    rows = conn.execute(
        """
        SELECT s.bookmaker_id, s.side, s.price, s.captured_at
        FROM odds_snapshots s
        WHERE s.market_id=?
        ORDER BY s.captured_at DESC
        """,
        (market_id,),
    ).fetchall()
    if not rows:
        return {}
    # last snapshot per (bookmaker, side)
    latest_per_book: dict[int, dict[str, float]] = {}
    seen_book_ts: dict[int, str] = {}
    for r in rows:
        b = r["bookmaker_id"]
        if b not in seen_book_ts:
            seen_book_ts[b] = r["captured_at"]
        if r["captured_at"] != seen_book_ts[b]:
            continue
        latest_per_book.setdefault(b, {})[r["side"]] = r["price"]
    # devig per book and average
    fair_probs_acc: dict[str, list[float]] = {}
    for prices in latest_per_book.values():
        fair = devig_proportional(prices)
        for side, p in fair.items():
            if not (math.isnan(p)):
                fair_probs_acc.setdefault(side, []).append(p)
    return {side: (sum(v) / len(v)) for side, v in fair_probs_acc.items() if v}


def clv_ratio(price_taken: float, closing_fair_prob: Optional[float]) -> float:
    if not closing_fair_prob or math.isnan(closing_fair_prob) or closing_fair_prob <= 0:
        return float("nan")
    return price_taken / fair_price(closing_fair_prob) - 1.0
