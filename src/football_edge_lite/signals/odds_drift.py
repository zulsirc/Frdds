"""Odds drift continuation family.

Bet the side whose consensus probability has been monotonically rising
across the most recent ``window`` snapshots, with cumulative drift
``min_drift``. The hypothesis is "the drift keeps drifting" — typically
much weaker than steam moves but worth scoring.
"""

from __future__ import annotations

from collections import defaultdict

from football_edge_lite.signals.base import BaseSignal, SignalBet, SignalContext, SignalRule
from football_edge_lite.utils.odds import devig_proportional


class OddsDrift(BaseSignal):
    family = "odds_drift"

    @classmethod
    def hypothesis_grid(cls, max_hypotheses: int = 20) -> list[SignalRule]:
        grid = []
        for min_drift in (0.005, 0.010, 0.020):
            for window in (3, 4):
                grid.append(SignalRule(
                    family=cls.family,
                    params={"min_drift": min_drift, "window": window},
                    label=f"drift_d{min_drift:.3f}_w{window}",
                ))
                if len(grid) >= max_hypotheses:
                    return grid
        return grid

    def evaluate(self, ctx: SignalContext) -> list[SignalBet]:
        min_drift = float(self.params["min_drift"])
        window = int(self.params["window"])

        snaps = ctx.pre_closing()
        if not snaps:
            return []
        by_time: dict[str, list[dict]] = defaultdict(list)
        for s in snaps:
            by_time[s["captured_at"]].append(s)
        timestamps = sorted(by_time.keys())
        if len(timestamps) < window:
            return []

        last = timestamps[-window:]
        cons_by_t = {t: _consensus(by_time[t]) for t in last}
        if any(not cons_by_t[t] for t in last):
            return []

        sides = list(cons_by_t[last[-1]].keys())
        for side in sides:
            series = [cons_by_t[t].get(side) for t in last]
            if any(p is None for p in series):
                continue
            if all(series[i] >= series[i - 1] for i in range(1, len(series))) and \
                    (series[-1] - series[0]) >= min_drift:
                snaps_now = by_time[last[-1]]
                offers = [s for s in snaps_now if s["side"] == side]
                if not offers:
                    continue
                best = max(offers, key=lambda s: s["price"])
                return [SignalBet(
                    event_id=ctx.event_id, market_id=ctx.market_id,
                    bookmaker_id=best["bookmaker_id"], side=side,
                    price_taken=best["price"], captured_at=last[-1],
                    minutes_to_event=None,
                    rule_label=f"drift_d{min_drift:.3f}_w{window}",
                )]
        return []


def _consensus(snaps: list[dict]) -> dict[str, float]:
    per_book: dict[int, dict[str, float]] = defaultdict(dict)
    for s in snaps:
        per_book[s["bookmaker_id"]][s["side"]] = s["price"]
    acc: dict[str, list[float]] = defaultdict(list)
    for prices in per_book.values():
        fair = devig_proportional(prices)
        for side, p in fair.items():
            if p == p:
                acc[side].append(p)
    return {s: sum(v) / len(v) for s, v in acc.items() if v}
