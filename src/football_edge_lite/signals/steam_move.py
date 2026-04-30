"""Steam move family.

A *steam move* is detected when the consensus fair probability for a side
shifts sharply within a short time window across multiple bookmakers. We
emit a bet on that side at the price available at the moment the move is
detected. The hypothesis is that the closing line will continue in the
direction of the move.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from football_edge_lite.signals.base import BaseSignal, SignalBet, SignalContext, SignalRule
from football_edge_lite.utils.odds import devig_proportional


class SteamMove(BaseSignal):
    family = "steam_move"

    @classmethod
    def hypothesis_grid(cls, max_hypotheses: int = 20) -> list[SignalRule]:
        grid = []
        for delta in (0.010, 0.020, 0.035):
            for window_steps in (1, 2):
                for min_books in (3, 4):
                    grid.append(SignalRule(
                        family=cls.family,
                        params={
                            "delta": delta,
                            "window_steps": window_steps,
                            "min_books": min_books,
                        },
                        label=f"steam_d{delta:.3f}_w{window_steps}_b{min_books}",
                    ))
                    if len(grid) >= max_hypotheses:
                        return grid
        return grid

    def evaluate(self, ctx: SignalContext) -> list[SignalBet]:
        delta = float(self.params["delta"])
        window_steps = int(self.params["window_steps"])
        min_books = int(self.params["min_books"])

        snaps = ctx.pre_closing()
        if not snaps:
            return []

        # group snaps by captured_at timestamp
        by_time: dict[str, list[dict]] = defaultdict(list)
        for s in snaps:
            by_time[s["captured_at"]].append(s)
        timestamps = sorted(by_time.keys())
        if len(timestamps) < window_steps + 1:
            return []

        bets: list[SignalBet] = []
        for i in range(window_steps, len(timestamps)):
            t_now = timestamps[i]
            t_prev = timestamps[i - window_steps]
            consensus_now = _consensus(by_time[t_now])
            consensus_prev = _consensus(by_time[t_prev])
            if not consensus_now or not consensus_prev:
                continue
            books_now = len({s["bookmaker_id"] for s in by_time[t_now]})
            if books_now < min_books:
                continue
            for side in consensus_now:
                if side not in consensus_prev:
                    continue
                # steam: prob increased by >= delta (price compressed)
                if (consensus_now[side] - consensus_prev[side]) >= delta:
                    # find best price for that side at the most-recent step
                    best = _best_price_for_side(by_time[t_now], side)
                    if not best:
                        continue
                    bets.append(SignalBet(
                        event_id=ctx.event_id,
                        market_id=ctx.market_id,
                        bookmaker_id=best["bookmaker_id"],
                        side=side,
                        price_taken=best["price"],
                        captured_at=t_now,
                        minutes_to_event=None,
                        rule_label=f"steam_d{delta:.3f}_w{window_steps}_b{min_books}",
                    ))
                    break  # one bet per market is plenty
        return bets[:1]


def _consensus(snaps: list[dict]) -> dict[str, float]:
    per_book: dict[int, dict[str, float]] = defaultdict(dict)
    for s in snaps:
        per_book[s["bookmaker_id"]][s["side"]] = s["price"]
    if not per_book:
        return {}
    acc: dict[str, list[float]] = defaultdict(list)
    for prices in per_book.values():
        fair = devig_proportional(prices)
        for side, p in fair.items():
            if p == p:  # not NaN
                acc[side].append(p)
    return {s: sum(v) / len(v) for s, v in acc.items() if v}


def _best_price_for_side(snaps: list[dict], side: str) -> dict[str, Any] | None:
    same_side = [s for s in snaps if s["side"] == side]
    if not same_side:
        return None
    return max(same_side, key=lambda s: s["price"])
