"""Late correction family.

Detected when, in the last ``late_steps`` snapshots before close, sharp
books move by ``min_drift``. We take the same side at the best soft offer
that's still available in that late window.
"""

from __future__ import annotations

from collections import defaultdict

from football_edge_lite.signals.base import BaseSignal, SignalBet, SignalContext, SignalRule
from football_edge_lite.utils.odds import devig_proportional


class LateCorrection(BaseSignal):
    family = "late_correction"

    @classmethod
    def hypothesis_grid(cls, max_hypotheses: int = 20) -> list[SignalRule]:
        grid = []
        for min_drift in (0.010, 0.020):
            for late_steps in (2, 3):
                grid.append(SignalRule(
                    family=cls.family,
                    params={"min_drift": min_drift, "late_steps": late_steps},
                    label=f"latecorr_d{min_drift:.3f}_l{late_steps}",
                ))
                if len(grid) >= max_hypotheses:
                    return grid
        return grid

    def evaluate(self, ctx: SignalContext) -> list[SignalBet]:
        min_drift = float(self.params["min_drift"])
        late_steps = int(self.params["late_steps"])

        snaps = ctx.pre_closing()
        if not snaps:
            return []
        by_time: dict[str, list[dict]] = defaultdict(list)
        for s in snaps:
            by_time[s["captured_at"]].append(s)
        timestamps = sorted(by_time.keys())
        if len(timestamps) < late_steps + 1:
            return []

        late = timestamps[-(late_steps + 1):]
        sharp_first = _sharp_consensus(by_time[late[0]], ctx)
        sharp_last = _sharp_consensus(by_time[late[-1]], ctx)
        if not sharp_first or not sharp_last:
            return []

        for side in sharp_last:
            if side not in sharp_first:
                continue
            if (sharp_last[side] - sharp_first[side]) >= min_drift:
                offers = [
                    s for s in by_time[late[-1]]
                    if s["side"] == side and ctx.book_tier.get(s["bookmaker_id"]) == "soft"
                ]
                if not offers:
                    continue
                best = max(offers, key=lambda s: s["price"])
                return [SignalBet(
                    event_id=ctx.event_id, market_id=ctx.market_id,
                    bookmaker_id=best["bookmaker_id"], side=side,
                    price_taken=best["price"], captured_at=late[-1],
                    minutes_to_event=None,
                    rule_label=f"latecorr_d{min_drift:.3f}_l{late_steps}",
                )]
        return []


def _sharp_consensus(snaps: list[dict], ctx: SignalContext) -> dict[str, float]:
    per_book: dict[int, dict[str, float]] = defaultdict(dict)
    for s in snaps:
        if ctx.book_tier.get(s["bookmaker_id"]) in ("sharp", "exchange"):
            per_book[s["bookmaker_id"]][s["side"]] = s["price"]
    if not per_book:
        return {}
    acc: dict[str, list[float]] = defaultdict(list)
    for prices in per_book.values():
        fair = devig_proportional(prices)
        for side, p in fair.items():
            if p == p:
                acc[side].append(p)
    return {s: sum(v) / len(v) for s, v in acc.items() if v}
