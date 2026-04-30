"""Time-to-event window bucketing."""

from __future__ import annotations

from datetime import datetime, timedelta

WINDOWS = (
    ("opening_to_24h", 24 * 60, float("inf")),
    ("24h_to_6h",      6 * 60,  24 * 60),
    ("6h_to_1h",       60,      6 * 60),
    ("1h_to_10min",    10,      60),
    ("very_late",      0,       10),
    ("post_kickoff",   -float("inf"), 0),
)


def minutes_to_event(captured_at: datetime, scheduled_at: datetime) -> float:
    return (scheduled_at - captured_at).total_seconds() / 60.0


def window_label(minutes_to_event_value: float) -> str:
    m = minutes_to_event_value
    for label, lo, hi in WINDOWS:
        if lo <= m < hi:
            return label
    return "unknown"
