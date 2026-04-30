"""Tiny stats helpers — pure stdlib."""

from __future__ import annotations

import math
import random
from typing import Iterable, Sequence


def mean(xs: Iterable[float]) -> float:
    xs = [x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))]
    return (sum(xs) / len(xs)) if xs else float("nan")


def stdev(xs: Sequence[float]) -> float:
    xs = [x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))]
    if len(xs) < 2:
        return float("nan")
    m = sum(xs) / len(xs)
    var = sum((x - m) ** 2 for x in xs) / (len(xs) - 1)
    return math.sqrt(var)


def pct_positive(xs: Iterable[float]) -> float:
    xs = list(xs)
    if not xs:
        return float("nan")
    return sum(1 for x in xs if x is not None and x > 0) / len(xs)


def quantile(xs: Sequence[float], q: float) -> float:
    if not xs:
        return float("nan")
    s = sorted(xs)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return s[lo]
    return s[lo] + (pos - lo) * (s[hi] - s[lo])


def max_drawdown(equity_curve: Sequence[float]) -> float:
    """Max peak-to-trough drawdown (in absolute units)."""
    if not equity_curve:
        return 0.0
    peak = equity_curve[0]
    mdd = 0.0
    for v in equity_curve:
        if v > peak:
            peak = v
        mdd = max(mdd, peak - v)
    return mdd


def bootstrap_mean_ci(
    xs: Sequence[float],
    iterations: int = 2000,
    alpha: float = 0.05,
    rng: random.Random | None = None,
) -> tuple[float, float, float]:
    """Return (mean, lower, upper) using percentile bootstrap of the mean."""
    rng = rng or random.Random(0)
    if not xs:
        return (float("nan"), float("nan"), float("nan"))
    n = len(xs)
    means = []
    for _ in range(iterations):
        sample = [xs[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    lo = means[int(alpha / 2 * iterations)]
    hi = means[int((1 - alpha / 2) * iterations) - 1]
    return (sum(xs) / n, lo, hi)


def bootstrap_p_value(xs: Sequence[float], iterations: int = 2000, rng: random.Random | None = None) -> float:
    """One-sided bootstrap p-value for H0: mean(xs) <= 0.

    Approximates Pr( resampled_mean <= 0 ). Conservative when xs is short.
    """
    rng = rng or random.Random(1)
    if len(xs) < 5:
        return float("nan")
    n = len(xs)
    cnt_neg = 0
    for _ in range(iterations):
        s = 0.0
        for _ in range(n):
            s += xs[rng.randrange(n)]
        if s / n <= 0:
            cnt_neg += 1
    return cnt_neg / iterations


def permutation_p_value(
    xs: Sequence[float], labels: Sequence[int], iterations: int = 2000, rng: random.Random | None = None
) -> float:
    """Permutation test: H0 says label assignment is independent of xs.

    Statistic: mean(xs[label==1]) - mean(xs[label==0]). Returns the p-value
    that the observed difference is as large as observed under random shuffles.
    """
    rng = rng or random.Random(2)
    if len(xs) != len(labels) or len(xs) < 4:
        return float("nan")

    def _diff(values, labs):
        a = [v for v, l in zip(values, labs) if l == 1]
        b = [v for v, l in zip(values, labs) if l == 0]
        if not a or not b:
            return 0.0
        return (sum(a) / len(a)) - (sum(b) / len(b))

    obs = _diff(xs, labels)
    perm_labels = list(labels)
    cnt = 0
    for _ in range(iterations):
        rng.shuffle(perm_labels)
        if _diff(xs, perm_labels) >= obs:
            cnt += 1
    return cnt / iterations


def benjamini_hochberg(p_values: Sequence[float], alpha: float = 0.05) -> list[bool]:
    """BH-FDR: returns rejection mask aligned with input order."""
    n = len(p_values)
    if n == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda x: (float("inf") if x[1] != x[1] else x[1]))
    rejections = [False] * n
    threshold = 0.0
    for rank, (_, p) in enumerate(indexed, start=1):
        if p != p:  # NaN
            continue
        bh = alpha * rank / n
        if p <= bh:
            threshold = bh
    for orig_idx, p in indexed:
        if p == p and p <= threshold:
            rejections[orig_idx] = True
    return rejections
