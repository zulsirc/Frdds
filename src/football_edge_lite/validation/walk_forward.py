"""Walk-forward split for hypothesis validation.

We slice events by ``scheduled_at`` into a single train window followed by
a single test window with an embargo gap. Bets are tagged with
``in_sample = 1`` if their event scheduled_at falls in the train window.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass
class WalkForwardSplit:
    train_start: datetime
    train_end: datetime
    test_start: datetime
    test_end: datetime


def build_split(
    conn: sqlite3.Connection,
    train_months: int,
    test_months: int,
    embargo_days: int,
) -> WalkForwardSplit | None:
    row = conn.execute(
        "SELECT MIN(scheduled_at) AS lo, MAX(scheduled_at) AS hi FROM events"
    ).fetchone()
    if not row or not row["lo"] or not row["hi"]:
        return None
    lo = datetime.fromisoformat(row["lo"])
    hi = datetime.fromisoformat(row["hi"])
    train_start = lo
    train_end = lo + timedelta(days=int(train_months * 30))
    test_start = train_end + timedelta(days=int(embargo_days))
    test_end = test_start + timedelta(days=int(test_months * 30))
    if test_end > hi:
        # squeeze test window to fit available data
        test_end = hi
    if train_end > hi:
        train_end = lo + (hi - lo) * 0.7
        test_start = train_end + timedelta(days=int(embargo_days))
        test_end = hi
    return WalkForwardSplit(train_start, train_end, test_start, test_end)


def tag_bets_in_sample(conn: sqlite3.Connection, split: WalkForwardSplit) -> dict[str, int]:
    n_train = conn.execute(
        """
        UPDATE bets
        SET in_sample = 1
        WHERE event_id IN (
            SELECT event_id FROM events
            WHERE scheduled_at >= ? AND scheduled_at <= ?
        )
        """,
        (split.train_start.isoformat(), split.train_end.isoformat()),
    ).rowcount
    n_test = conn.execute(
        """
        UPDATE bets
        SET in_sample = 0
        WHERE event_id IN (
            SELECT event_id FROM events
            WHERE scheduled_at >= ? AND scheduled_at <= ?
        )
        """,
        (split.test_start.isoformat(), split.test_end.isoformat()),
    ).rowcount
    # bets that fall in the embargo window: leave as 0 / ignore — they will
    # be filtered out of the test slice by the scheduled_at range.
    conn.commit()
    return {"n_train": int(n_train or 0), "n_test": int(n_test or 0)}
