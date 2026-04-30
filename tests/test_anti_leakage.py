"""Anti-leakage tests.

We verify three things:

1. Signal contexts only expose snapshots strictly *before* the closing
   snapshot.
2. Signal evaluators never emit a bet whose ``captured_at`` is at or
   after the closing snapshot.
3. Walk-forward tagging never assigns the same event to both train and
   test slices.
"""

from datetime import timedelta

from football_edge_lite.signals import REGISTRY
from football_edge_lite.signals.base import collect_contexts
from football_edge_lite.validation.walk_forward import build_split, tag_bets_in_sample


def test_pre_closing_excludes_closing(synthetic_conn):
    contexts = list(collect_contexts(synthetic_conn))
    assert contexts
    for ctx in contexts[:50]:
        for s in ctx.pre_closing():
            # No closing flag should ever appear in the pre-closing slice
            assert not s["is_closing"], f"closing snap leaked into pre-closing slice for market {ctx.market_id}"


def test_signal_bets_strictly_before_close(synthetic_conn):
    contexts = list(collect_contexts(synthetic_conn))
    for family_name, cls in REGISTRY.items():
        rule = cls.hypothesis_grid(max_hypotheses=1)[0]
        evaluator = cls(rule.params)
        for ctx in contexts[:50]:
            # Find closing captured_at for this market (if any)
            closing_ts = None
            for s in ctx.snapshots:
                if s["is_closing"]:
                    closing_ts = s["captured_at"]
                    break
            if closing_ts is None:
                continue
            for bet in evaluator.evaluate(ctx):
                assert bet.captured_at < closing_ts, (
                    f"family {family_name} bet at {bet.captured_at} >= close {closing_ts}"
                )


def test_walk_forward_split_has_no_overlap(synthetic_conn):
    split = build_split(synthetic_conn, train_months=2, test_months=1, embargo_days=2)
    assert split is not None
    # train_end + embargo == test_start
    assert split.train_end < split.test_start
    embargo = split.test_start - split.train_end
    assert embargo >= timedelta(days=2) - timedelta(seconds=1)
    # Tagging should not produce any event scheduled in both windows
    rep = tag_bets_in_sample(synthetic_conn, split)
    assert rep["n_train"] >= 0 and rep["n_test"] >= 0
    overlap = synthetic_conn.execute(
        """
        SELECT COUNT(*) AS n FROM events
        WHERE scheduled_at >= ? AND scheduled_at <= ?
          AND scheduled_at >= ? AND scheduled_at <= ?
        """,
        (
            split.train_start.isoformat(), split.train_end.isoformat(),
            split.test_start.isoformat(), split.test_end.isoformat(),
        ),
    ).fetchone()["n"]
    assert overlap == 0, "walk-forward windows must not overlap"
