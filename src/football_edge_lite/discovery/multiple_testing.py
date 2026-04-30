"""Multiple-comparisons correction.

Discovery generates many hypotheses across many groups. The risk: the
"best" hypothesis is bound to look great by chance alone. We apply
Benjamini–Hochberg to the bootstrap p-values of out-of-sample CLV.
"""

from __future__ import annotations

from typing import Any, Sequence

from football_edge_lite.utils.stats import benjamini_hochberg


def adjust(rows: Sequence[dict[str, Any]], alpha: float = 0.05) -> list[dict[str, Any]]:
    """Append ``adjusted_significant`` flag to each row in-place."""
    p_values = [r.get("test_clv_p") for r in rows]
    rejections = benjamini_hochberg([p if p is not None else float("nan") for p in p_values], alpha=alpha)
    out = []
    for r, ok in zip(rows, rejections):
        nr = dict(r)
        nr["adjusted_significant"] = bool(ok)
        out.append(nr)
    return out
