"""Consensus confirmation family.

Bet a side only after the consensus across all books has moved in that
direction by at least ``min_drift`` between two snapshots, AND the drift
is monotonic across the most recent ``confirm_steps`` snapshots.
"""

from __future__ import annotations

from collections import defaultdict

from football_edge_lite.signals.base import BaseSignal, SignalBet, SignalContext, SignalRule
from football_edge_lite.utils.odds import devig_proportional


class ConsensusConfirmation(BaseSignal):
    family = "consensus_confirmation"

    @classmethod
    def hypothesis_grid(cls, max_hypotheses: int = 20) -> list[SignalRule]:
        grid = []
        for d in (0.010, 0.020):
            for steps in (2, 3):
                grid.append(SignalRule(
                    family=cls.family,
                    params={"min_drift": d, "confirm_steps": steps},
                    label=f"consconf_d{d:.3f}_s{steps}",
                ))
                if len(grid) >= max_hypotheses:
                    return grid
        return grid

    def evaluate(self, ctx: SignalContext) -> list[SignalBet]:
        min_drift = float(self.params["min_drift"])
        steps = int(self.params["confirm_steps"])
        snaps = ctx.pre_closing()
        if not snaps:
            return []
        by_time: dict[str, list[dict]] = defaultdict(list)
        for s in snaps:
            by_time[s["captured_at"]].append(s)
        timestamps = sorted(by_time.keys())
        if len(timestamps) < steps + 1:
            return []
        cons_by_t = {ts: _consensus(by_time[ts]) for ts in timestamps}

        for i in range(steps, len(timestamps)):
            window = [cons_by_t[t] for t in timestamps[i - steps:i + 1]]
            if any(not w for w in window):
                continue
            sides = list(window[-1].keys())
            for side in sides:
                series = [w.get(side) for w in window]
                if any(p is None for p in series):
                    continue
                if all(series[j] >= series[j - 1] for j in range(1, len(series))) and \
                        (series[-1] - series[0]) >= min_drift:
                    snaps_now = by_time[timestamps[i]]
                    matches = [s for s in snaps_now if s["side"] == side]
                    if not matches:
                        continue
                    best = max(matches, key=lambda s: s["price"])
                    return [SignalBet(
                        event_id=ctx.event_id, market_id=ctx.market_id,
                        bookmaker_id=best["bookmaker_id"],
                        side=side, price_taken=best["price"],
                        captured_at=timestamps[i], minutes_to_event=None,
                        rule_label=f"consconf_d{min_drift:.3f}_s{steps}",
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
