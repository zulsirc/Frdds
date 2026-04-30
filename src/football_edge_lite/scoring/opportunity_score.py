"""Final opportunity score.

A weighted combination — weights come from ``ranking.weights`` in the
config. Components are expected to be in [0, 1] (except ``overfit`` which
appears with a *negative* weight).
"""

from __future__ import annotations

from typing import Mapping


def final_opportunity_score(
    components: Mapping[str, float],
    weights: Mapping[str, float],
) -> float:
    s = 0.0
    for k, w in weights.items():
        v = components.get(k)
        if v is None:
            continue
        s += w * float(v)
    return s
