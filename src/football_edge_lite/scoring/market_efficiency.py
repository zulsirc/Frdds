"""Market efficiency score.

A unitless score in [0, 1] where higher = more efficient market (less
opportunity). Based on signals from ``efficiency_scan``: low open→close
drift, low cross-book dispersion, low stale-offer ratio, low overround.

The inverse — ``inefficiency_opportunity_score`` — is roughly ``1 - eff``,
shifted by a few additional factors (dispersion, stale ratio, sample size).
"""

from __future__ import annotations

from football_edge_lite.discovery.efficiency_scan import GroupEfficiency


def market_efficiency_score(g: GroupEfficiency) -> float:
    drift = max(0.0, min(g.avg_open_close_drift / 0.05, 1.0))
    disp = max(0.0, min(g.avg_dispersion / 0.05, 1.0))
    stale = max(0.0, min(g.stale_ratio, 1.0))
    overround = max(0.0, min(g.avg_overround_close / 0.10, 1.0))
    # high efficiency = low drift + low dispersion + low stale + low overround
    return 1.0 - 0.30 * drift - 0.30 * disp - 0.20 * stale - 0.20 * overround


def inefficiency_opportunity_score(g: GroupEfficiency) -> float:
    drift = max(0.0, min(g.avg_open_close_drift / 0.05, 1.0))
    disp = max(0.0, min(g.avg_dispersion / 0.05, 1.0))
    stale = max(0.0, min(g.stale_ratio, 1.0))
    sample = 1.0 if g.n_events >= 200 else g.n_events / 200
    return min(1.0, 0.40 * drift + 0.25 * disp + 0.25 * stale + 0.10 * sample)
