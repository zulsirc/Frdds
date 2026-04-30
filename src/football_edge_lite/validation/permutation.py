"""Permutation test wrapper."""

from __future__ import annotations

from typing import Sequence

from football_edge_lite.utils.stats import permutation_p_value


def in_sample_vs_oos(values_train: Sequence[float], values_test: Sequence[float], iterations: int = 2000) -> float:
    """Test whether train mean > test mean by chance.

    Uses a label permutation: returns the p-value that the observed
    train>test gap is at least as large as random labelings would produce.
    Smaller p ⇒ stronger evidence of train/test degradation (overfitting).
    """
    if not values_train or not values_test:
        return float("nan")
    xs = list(values_train) + list(values_test)
    labels = [1] * len(values_train) + [0] * len(values_test)
    return permutation_p_value(xs, labels, iterations=iterations)
