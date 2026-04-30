"""Stale odds family.

For each pre-closing snapshot, we look at every bookmaker independently:
if a single book is offering a price whose implied (devigged) probability
is lower than the consensus minus ``stale_threshold``, that price is
"stale" — we take it. Hypothesis: the stale price won't survive to close.
"""

from __future__ import annotations

from collections import defaultdict

from football_edge_lite.signals.base import BaseSignal, SignalBet, SignalContext, SignalRule
from football_edge_lite.utils.odds import devig_proportional


class StaleOdds(BaseSignal):
    family = "stale_odds"

    @classmethod
    def hypothesis_grid(cls, max_hypotheses: int = 20) -> list[SignalRule]:
        grid = []
        for stale in (0.010, 0.015, 0.025, 0.040):
            for min_books_consensus in (3, 4, 5):
                grid.append(SignalRule(
                    family=cls.family,
                    params={"stale_threshold": stale, "min_books": min_books_consensus},
                    label=f"stale_t{stale:.3f}_b{min_books_consensus}",
                ))
                if len(grid) >= max_hypotheses:
                    return grid
        return grid

    def evaluate(self, ctx: SignalContext) -> list[SignalBet]:
        stale_threshold = float(self.params["stale_threshold"])
        min_books = int(self.params["min_books"])

        snaps = ctx.pre_closing()
        if not snaps:
            return []

        by_time: dict[str, list[dict]] = defaultdict(list)
        for s in snaps:
            by_time[s["captured_at"]].append(s)

        bets: list[SignalBet] = []
        for ts in sorted(by_time.keys()):
            slist = by_time[ts]
            per_book: dict[int, dict[str, float]] = defaultdict(dict)
            for s in slist:
                per_book[s["bookmaker_id"]][s["side"]] = s["price"]
            if len(per_book) < min_books:
                continue
            consensus = _consensus(per_book.values())
            if not consensus:
                continue
            best_offer = None
            best_gap = 0.0
            for bid, prices in per_book.items():
                fair = devig_proportional(prices)
                for side, p in fair.items():
                    if p != p:
                        continue
                    gap = consensus.get(side, p) - p
                    if gap >= stale_threshold and gap > best_gap:
                        best_gap = gap
                        # take the actual decimal price for that side at this book
                        best_offer = (bid, side, prices[side], ts)
            if best_offer:
                bid, side, price, when = best_offer
                bets.append(SignalBet(
                    event_id=ctx.event_id,
                    market_id=ctx.market_id,
                    bookmaker_id=bid,
                    side=side,
                    price_taken=price,
                    captured_at=when,
                    minutes_to_event=None,
                    rule_label=f"stale_t{stale_threshold:.3f}_b{min_books}",
                ))
                break  # one bet per market
        return bets


def _consensus(per_book) -> dict[str, float]:
    acc: dict[str, list[float]] = defaultdict(list)
    for prices in per_book:
        fair = devig_proportional(prices)
        for side, p in fair.items():
            if p == p:
                acc[side].append(p)
    return {s: sum(v) / len(v) for s, v in acc.items() if v}
