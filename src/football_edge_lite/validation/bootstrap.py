"""Bootstrap confidence intervals & p-values."""

from __future__ import annotations

from typing import Sequence

from football_edge_lite.utils.stats import bootstrap_mean_ci, bootstrap_p_value


def mean_ci(xs: Sequence[float], iterations: int = 2000) -> tuple[float, float, float]:
    return bootstrap_mean_ci(xs, iterations=iterations)


def p_value_positive_mean(xs: Sequence[float], iterations: int = 2000) -> float:
    return bootstrap_p_value(xs, iterations=iterations)
