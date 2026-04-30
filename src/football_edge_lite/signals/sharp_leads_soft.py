"""Sharp leads soft family.

We compare the consensus fair probability among ``sharp/exchange`` books
to the consensus among ``soft`` books. When the sharp consensus moves
ahead of the soft consensus by at least ``edge_threshold``, we bet the
side that the sharp books prefer at the *best soft price still on offer*.

Hypothesis: soft books will adjust toward the sharp consensus, so the
soft offer is stale.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from football_edge_lite.signals.base import BaseSignal, SignalBet, SignalContext, SignalRule
from football_edge_lite.utils.odds import devig_proportional


class SharpLeadsSoft(BaseSignal):
    family = "sharp_leads_soft"

    @classmethod
    def hypothesis_grid(cls, max_hypotheses: int = 20) -> list[SignalRule]:
        grid = []
        for edge in (0.005, 0.010, 0.020, 0.035):
            for min_sharps in (1, 2):
                for min_softs in (2, 3):
                    grid.append(SignalRule(
                        family=cls.family,
                        params={"edge_threshold": edge, "min_sharps": min_sharps, "min_softs": min_softs},
                        label=f"sharpvssoft_e{edge:.3f}_s{min_sharps}_o{min_softs}",
                    ))
                    if len(grid) >= max_hypotheses:
                        return grid
        return grid

    def evaluate(self, ctx: SignalContext) -> list[SignalBet]:
        edge_threshold = float(self.params["edge_threshold"])
        min_sharps = int(self.params["min_sharps"])
        min_softs = int(self.params["min_softs"])

        snaps = ctx.pre_closing()
        if not snaps:
            return []

        by_time: dict[str, list[dict]] = defaultdict(list)
        for s in snaps:
            by_time[s["captured_at"]].append(s)
        timestamps = sorted(by_time.keys())

        bets: list[SignalBet] = []
        for ts in timestamps:
            slist = by_time[ts]
            sharps = [s for s in slist if ctx.book_tier.get(s["bookmaker_id"]) in ("sharp", "exchange")]
            softs = [s for s in slist if ctx.book_tier.get(s["bookmaker_id"]) == "soft"]
            if len({s["bookmaker_id"] for s in sharps}) < min_sharps:
                continue
            if len({s["bookmaker_id"] for s in softs}) < min_softs:
                continue
            sharp_fair = _consensus(sharps)
            soft_fair = _consensus(softs)
            if not sharp_fair or not soft_fair:
                continue

            for side in sharp_fair:
                if side not in soft_fair:
                    continue
                # sharp consensus says the side is more likely than the softs do
                if (sharp_fair[side] - soft_fair[side]) >= edge_threshold:
                    soft_offers = [s for s in softs if s["side"] == side]
                    if not soft_offers:
                        continue
                    best = max(soft_offers, key=lambda s: s["price"])
                    bets.append(SignalBet(
                        event_id=ctx.event_id,
                        market_id=ctx.market_id,
                        bookmaker_id=best["bookmaker_id"],
                        side=side,
                        price_taken=best["price"],
                        captured_at=ts,
                        minutes_to_event=None,
                        rule_label=self.params_label(),
                    ))
                    break
            if bets:
                break  # at most one bet per market per evaluator
        return bets

    def params_label(self) -> str:
        return (
            f"sharpvssoft_e{self.params['edge_threshold']:.3f}"
            f"_s{self.params['min_sharps']}_o{self.params['min_softs']}"
        )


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
            if p == p:
                acc[side].append(p)
    return {s: sum(v) / len(v) for s, v in acc.items() if v}
