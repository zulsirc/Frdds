"""Data trust score.

Penalises small samples, missing results, missing opening/closing snaps,
too-few books, sparse snapshots. Returns a value in [0, 1].
"""

from __future__ import annotations

from football_edge_lite.normalize.quality import GroupQuality


def data_trust_score(q: GroupQuality) -> float:
    sample = min(1.0, q.sample_size / 300)
    books = min(1.0, q.n_bookmakers / 4)
    results = q.pct_with_results
    opening = q.pct_with_opening
    closing = q.pct_with_closing
    snap_density = min(1.0, q.avg_snapshots_per_event / 10)
    return (
        0.30 * sample
        + 0.15 * books
        + 0.20 * results
        + 0.10 * opening
        + 0.10 * closing
        + 0.15 * snap_density
    )
