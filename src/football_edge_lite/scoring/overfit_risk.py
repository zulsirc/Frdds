"""Overfit risk scoring.

A higher score means more reasons to suspect the candidate's positive
signal is a false discovery: thin sample, large train→test degradation,
weak permutation evidence, dependence on a single league/season.
"""

from __future__ import annotations

import math


def overfit_risk_score(
    bets_test: int,
    train_clv: float | None,
    test_clv: float | None,
    permutation_p: float | None,
    bootstrap_p: float | None,
    league_concentration: float = 0.0,
    n_hypotheses_tested: int = 0,
) -> float:
    """All inputs optional; missing inputs assumed neutral."""
    score = 0.0
    if bets_test < 30:
        score += 0.35
    if train_clv is not None and test_clv is not None and not math.isnan(train_clv) and not math.isnan(test_clv):
        degradation = max(0.0, train_clv - test_clv)
        score += min(0.30, degradation * 5.0)
    if permutation_p is not None and not math.isnan(permutation_p):
        # high p (no significant difference) is fine; very low p means
        # train >> test (degradation) — overfit signal
        if permutation_p <= 0.05:
            score += 0.15
    if bootstrap_p is not None and not math.isnan(bootstrap_p):
        if bootstrap_p > 0.1:
            score += 0.10
    if league_concentration > 0.6:
        score += 0.10
    if n_hypotheses_tested > 50:
        score += 0.05
    return min(1.0, score)
