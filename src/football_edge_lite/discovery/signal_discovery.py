"""Phase 3 — Signal discovery.

For each enabled signal family, expand the hypothesis grid, run every
hypothesis against every market, settle each emitted bet, and compute the
CLV / ROI per bet. Bets are persisted to the ``bets`` table; per-hypothesis
aggregates land in ``hypotheses``.

Anti-leakage is enforced at three places:

1. ``signals.base.SignalContext.pre_closing`` — signals never see closing
   snapshots or anything after them.
2. ``settle_bet`` — bets settle only against the stored result, never
   against the snapshots used to generate them.
3. The walk-forward layer (``validation.walk_forward``) splits bets into
   train / test windows by event scheduled_at + embargo days.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from typing import Any, Iterable, Mapping

from football_edge_lite.normalize.clv import closing_fair_for_market, clv_ratio
from football_edge_lite.signals import REGISTRY
from football_edge_lite.signals.base import BaseSignal, SignalBet, SignalContext, collect_contexts
from football_edge_lite.utils.odds import line_bucket


def _winner_key(family: str, name: str, period: str, line_bucket_str: str) -> str:
    line_str = "" if line_bucket_str == "none" else line_bucket_str.lstrip("+").rstrip()
    # synthetic ingest uses raw line value formatted as f"{line:.2f}"
    # line_bucket() formats with sign; we strip the sign here to match.
    return f"{family}|{name}|{period}|{line_str}"


def settle_bet(
    bet: SignalBet, market_meta: dict[str, Any], result_extras: dict[str, Any] | None,
) -> tuple[float, str | None]:
    """Return (pnl_units_per_1_stake, winner_or_None).

    ``pnl_units = price_taken - 1`` if win, ``-1`` if loss, ``0`` if push.
    Returns (NaN, None) if the bet can't be settled (no result).
    """
    if not result_extras:
        return float("nan"), None
    winners = result_extras.get("winners") if isinstance(result_extras, Mapping) else None
    if not isinstance(winners, Mapping):
        return float("nan"), None

    family = market_meta["market_family"]
    name = market_meta["market_type"]
    period = market_meta["period"] or "match"
    line_bucket_str = market_meta["line_bucket"] or "none"

    # try the natural key from synthetic generator
    line_str_normalized = ""
    if line_bucket_str not in ("none", None):
        # market line is stored with sign by line_bucket(); strip it for this key
        try:
            line_str_normalized = f"{float(line_bucket_str):.2f}"
        except ValueError:
            line_str_normalized = line_bucket_str

    candidate_keys = [
        f"{family}|{name}|{period}|{line_str_normalized}",
        f"{family}|{name}|{period}|",
    ]
    winner = None
    for k in candidate_keys:
        if k in winners:
            winner = winners[k]
            break
    if winner is None:
        return float("nan"), None

    if bet.side == winner:
        return bet.price_taken - 1.0, winner
    return -1.0, winner


def run_signal_discovery(
    conn: sqlite3.Connection,
    families: Iterable[str],
    max_hypotheses_per_family: int = 100,
) -> dict[str, Any]:
    contexts = list(collect_contexts(conn))
    market_meta_by_id = {
        c.market_id: {
            "market_family": c.market_family,
            "market_type": c.market_type,
            "period": c.period,
            "line_bucket": c.line_bucket,
        }
        for c in contexts
    }
    closing_fair_cache: dict[int, dict[str, float]] = {}

    # Pre-load results
    res_rows = conn.execute(
        "SELECT event_id, extras_json FROM results"
    ).fetchall()
    results_by_event: dict[int, dict[str, Any]] = {}
    for r in res_rows:
        try:
            extras = json.loads(r["extras_json"]) if r["extras_json"] else {}
        except json.JSONDecodeError:
            extras = {}
        results_by_event[int(r["event_id"])] = extras

    # We'll write hypothesis aggregates per (group_key, family, rule_label).
    # group_key matches discovery_groups primary key combo.
    hyp_agg: dict[tuple, dict[str, Any]] = defaultdict(lambda: {
        "family": "", "rule_label": "", "bets": [], "settled": [],
    })

    bets_to_insert: list[dict[str, Any]] = []

    for family in families:
        if family not in REGISTRY:
            continue
        cls: type[BaseSignal] = REGISTRY[family]
        rules = cls.hypothesis_grid(max_hypotheses=max_hypotheses_per_family)
        for rule in rules:
            evaluator = cls(rule.params)
            for ctx in contexts:
                bets = evaluator.evaluate(ctx)
                if not bets:
                    continue
                # closing fair (per market) — cached
                if ctx.market_id not in closing_fair_cache:
                    closing_fair_cache[ctx.market_id] = closing_fair_for_market(conn, ctx.market_id)
                cf = closing_fair_cache[ctx.market_id]

                meta = market_meta_by_id[ctx.market_id]
                bg = "sharp_or_exchange"
                # group_key (without market_id) for hyp aggregation
                gkey = (
                    ctx.sport, ctx.country, ctx.league,
                    ctx.market_family, ctx.market_type,
                    ctx.line_bucket, ctx.period,
                    "mixed",  # bookmaker_group at signal-level: signals can use any book
                )

                extras = results_by_event.get(ctx.event_id) or {}
                for b in bets:
                    pnl, _ = settle_bet(b, meta, extras)
                    fair_p = cf.get(b.side, float("nan"))
                    clv = clv_ratio(b.price_taken, fair_p)
                    ag_key = gkey + (rule.family, rule.label)
                    hyp_agg[ag_key]["family"] = rule.family
                    hyp_agg[ag_key]["rule_label"] = rule.label
                    hyp_agg[ag_key]["bets"].append((b, clv, pnl))
                    bets_to_insert.append({
                        "rule": rule, "bet": b, "pnl": pnl, "clv": clv,
                        "fair_p": fair_p, "scheduled_at": ctx.scheduled_at,
                        "gkey": gkey,
                    })
    # persist bets
    n_inserted = _persist_bets(conn, bets_to_insert)
    return {
        "n_hypothesis_runs": len(hyp_agg),
        "n_bets": n_inserted,
        "aggregates": _serialize_agg(hyp_agg),
    }


def _persist_bets(conn: sqlite3.Connection, items: list[dict[str, Any]]) -> int:
    if not items:
        return 0
    with conn:
        for it in items:
            b: SignalBet = it["bet"]
            conn.execute(
                """
                INSERT INTO bets
                  (event_id, market_id, bookmaker_id, side, price_taken,
                   price_close_fair, clv, pnl_units, captured_at,
                   minutes_to_event, in_sample)
                VALUES (?,?,?,?,?,?,?,?,?,?,0)
                """,
                (
                    b.event_id, b.market_id, b.bookmaker_id, b.side, b.price_taken,
                    None if math.isnan(it["fair_p"]) else 1.0 / it["fair_p"]
                    if it["fair_p"] > 0 else None,
                    None if math.isnan(it["clv"]) else it["clv"],
                    None if math.isnan(it["pnl"]) else it["pnl"],
                    b.captured_at,
                    b.minutes_to_event,
                ),
            )
    return len(items)


def _serialize_agg(hyp_agg: dict[tuple, dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for key, payload in hyp_agg.items():
        bets = payload["bets"]
        clvs = [c for _, c, _ in bets if c == c]
        pnls = [p for _, _, p in bets if p == p]
        out.append({
            "sport": key[0], "country": key[1], "league": key[2],
            "market_family": key[3], "market_type": key[4],
            "line_bucket": key[5], "period": key[6], "bookmaker_group": key[7],
            "family": key[8], "rule_label": key[9],
            "n_bets": len(bets),
            "avg_clv": (sum(clvs) / len(clvs)) if clvs else float("nan"),
            "pct_pos_clv": (sum(1 for c in clvs if c > 0) / len(clvs)) if clvs else float("nan"),
            "avg_roi": (sum(pnls) / len(pnls)) if pnls else float("nan"),
        })
    return out
