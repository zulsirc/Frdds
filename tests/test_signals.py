"""Signals end-to-end: each family must run without raising and produce
zero or more bets on the synthetic dataset."""

from football_edge_lite.signals import REGISTRY
from football_edge_lite.signals.base import collect_contexts


def test_all_families_runnable(synthetic_conn):
    contexts = list(collect_contexts(synthetic_conn))
    assert contexts, "synthetic ingest should have produced at least one market"
    for family_name, cls in REGISTRY.items():
        rules = cls.hypothesis_grid(max_hypotheses=2)
        assert rules, f"family {family_name} produced no hypotheses"
        rule = rules[0]
        evaluator = cls(rule.params)
        # iterate over a few markets to make sure no rule explodes
        for ctx in contexts[:30]:
            bets = evaluator.evaluate(ctx)
            for b in bets:
                assert b.event_id == ctx.event_id
                assert b.market_id == ctx.market_id
                assert b.price_taken > 1.0
                assert b.side
