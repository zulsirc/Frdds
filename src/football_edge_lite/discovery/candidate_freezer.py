"""Phase 4 finishing — candidate freezer.

Persists a frozen snapshot of a chosen hypothesis: the rule, the periods,
and the rationale + risks. Frozen candidates are what should be tested in
shadow live or forward sample.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any, Mapping


def freeze_candidate(
    conn: sqlite3.Connection,
    hypothesis_id: int,
    rationale: str,
    train_period: str,
    test_period: str,
    risks: str,
) -> int:
    row = conn.execute(
        "SELECT discovery_group_id FROM hypotheses WHERE hypothesis_id=?",
        (hypothesis_id,),
    ).fetchone()
    if not row:
        raise ValueError(f"hypothesis_id {hypothesis_id} not found")
    with conn:
        cur = conn.execute(
            """
            INSERT INTO frozen_candidates
              (discovery_group_id, hypothesis_id, frozen_at, rationale,
               train_period, test_period, risks)
            VALUES (?,?,?,?,?,?,?)
            """,
            (
                int(row["discovery_group_id"]),
                hypothesis_id,
                datetime.utcnow().isoformat(timespec="seconds"),
                rationale, train_period, test_period, risks,
            ),
        )
        conn.execute(
            "UPDATE discovery_groups SET status='frozen_candidate' WHERE discovery_group_id=?",
            (int(row["discovery_group_id"]),),
        )
        conn.execute(
            "UPDATE hypotheses SET final_status='frozen_candidate' WHERE hypothesis_id=?",
            (hypothesis_id,),
        )
    return int(cur.lastrowid)


def auto_freeze_top(conn: sqlite3.Connection, max_candidates: int = 3) -> list[int]:
    """Convenience: freeze the top N hypotheses currently flagged
    ``ready_for_shadow``."""
    rows = conn.execute(
        """
        SELECT h.hypothesis_id, dg.final_opportunity_score, dg.status, dg.sport, dg.market_family
        FROM hypotheses h
        JOIN discovery_groups dg USING (discovery_group_id)
        WHERE dg.status = 'ready_for_shadow'
        ORDER BY dg.final_opportunity_score DESC NULLS LAST
        LIMIT ?
        """,
        (max_candidates,),
    ).fetchall()
    out = []
    for r in rows:
        cid = freeze_candidate(
            conn,
            int(r["hypothesis_id"]),
            rationale=f"auto-frozen: {r['sport']}/{r['market_family']} ranked top by final_opportunity",
            train_period="auto",
            test_period="auto",
            risks="auto-frozen — verify in shadow live before sizing.",
        )
        out.append(cid)
    return out
