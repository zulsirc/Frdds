"""Reverse line movement (RLM) family.

Detected when public/soft books move one direction while sharp books move
the opposite direction. We bet the *sharp* side at the soft offer (which
is moving away from sharp consensus, so it's stale by definition).
"""

from __future__ import annotations

from collections import defaultdict

from football_edge_lite.signals.base import BaseSignal, SignalBet, SignalContext, SignalRule
from football_edge_lite.utils.odds import devig_proportional


class ReverseLineMovement(BaseSignal):
    family = "reverse_line_movement"

    @classmethod
    def hypothesis_grid(cls, max_hypotheses: int = 20) -> list[SignalRule]:
        grid = []
        for soft_drift in (0.010, 0.020):
            for sharp_counter in (0.005, 0.015):
                grid.append(SignalRule(
                    family=cls.family,
                    params={"soft_drift": soft_drift, "sharp_counter": sharp_counter},
                    label=f"rlm_s{soft_drift:.3f}_c{sharp_counter:.3f}",
                ))
                if len(grid) >= max_hypotheses:
                    return grid
        return grid

    def evaluate(self, ctx: SignalContext) -> list[SignalBet]:
        soft_drift = float(self.params["soft_drift"])
        sharp_counter = float(self.params["sharp_counter"])

        snaps = ctx.pre_closing()
        if not snaps:
            return []
        by_time: dict[str, list[dict]] = defaultdict(list)
        for s in snaps:
            by_time[s["captured_at"]].append(s)
        timestamps = sorted(by_time.keys())
        if len(timestamps) < 2:
            return []

        for i in range(1, len(timestamps)):
            t0, t1 = timestamps[i - 1], timestamps[i]
            soft_t0 = _consensus_filter(by_time[t0], ctx, "soft")
            soft_t1 = _consensus_filter(by_time[t1], ctx, "soft")
            sharp_t0 = _consensus_filter(by_time[t0], ctx, "sharp_or_exchange")
            sharp_t1 = _consensus_filter(by_time[t1], ctx, "sharp_or_exchange")
            if not (soft_t0 and soft_t1 and sharp_t0 and sharp_t1):
                continue
            for side in soft_t1:
                if side not in sharp_t1:
                    continue
                d_soft = soft_t1.get(side, 0) - soft_t0.get(side, 0)
                d_sharp = sharp_t1.get(side, 0) - sharp_t0.get(side, 0)
                # soft moved AWAY from this side, sharp moved TOWARD it
                if d_soft <= -soft_drift and d_sharp >= sharp_counter:
                    soft_offers = [
                        s for s in by_time[t1]
                        if s["side"] == side and ctx.book_tier.get(s["bookmaker_id"]) == "soft"
                    ]
                    if not soft_offers:
                        continue
                    best = max(soft_offers, key=lambda s: s["price"])
                    return [SignalBet(
                        event_id=ctx.event_id, market_id=ctx.market_id,
                        bookmaker_id=best["bookmaker_id"], side=side,
                        price_taken=best["price"], captured_at=t1,
                        minutes_to_event=None,
                        rule_label=f"rlm_s{soft_drift:.3f}_c{sharp_counter:.3f}",
                    )]
        return []


def _consensus_filter(snaps: list[dict], ctx: SignalContext, group: str) -> dict[str, float]:
    if group == "soft":
        keep = lambda b: ctx.book_tier.get(b) == "soft"
    else:
        keep = lambda b: ctx.book_tier.get(b) in ("sharp", "exchange")
    per_book: dict[int, dict[str, float]] = defaultdict(dict)
    for s in snaps:
        if keep(s["bookmaker_id"]):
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
