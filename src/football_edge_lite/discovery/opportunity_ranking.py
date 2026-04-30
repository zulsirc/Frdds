"""Phase 4 helper — opportunity ranking.

Pulls everything together: per-(group × hypothesis) we compute train/test
CLV & ROI, bootstrap p-values, permutation p-values, robustness against
delay/slippage, and the final opportunity score. Updates
``discovery_groups`` with the best score per group, and writes hypothesis
rows.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping

from football_edge_lite.discovery.efficiency_scan import GroupEfficiency, scan_efficiency
from football_edge_lite.discovery.multiple_testing import adjust
from football_edge_lite.normalize.quality import GroupQuality, assess_groups
from football_edge_lite.scoring.data_trust import data_trust_score
from football_edge_lite.scoring.market_efficiency import (
    inefficiency_opportunity_score,
    market_efficiency_score,
)
from football_edge_lite.scoring.opportunity_score import final_opportunity_score
from football_edge_lite.scoring.overfit_risk import overfit_risk_score
from football_edge_lite.utils.stats import bootstrap_p_value
from football_edge_lite.validation.permutation import in_sample_vs_oos


@dataclass
class HypothesisResult:
    sport: str
    country: str
    league: str
    market_family: str
    market_type: str
    line_bucket: str
    period: str
    bookmaker_group: str
    family: str
    rule_label: str
    n_train: int
    n_test: int
    train_clv: float
    test_clv: float
    train_roi: float
    test_roi: float
    pct_pos_clv_test: float
    bootstrap_p_test_clv: float
    permutation_p: float
    robustness_score: float
    data_trust: float
    efficiency_score: float
    inefficiency_score: float
    overfit_risk: float
    final_opportunity: float
    status: str


def rank_opportunities(
    conn: sqlite3.Connection,
    weights: Mapping[str, float],
    bootstrap_iterations: int = 2000,
    permutation_iterations: int = 2000,
    execution_delays: Iterable[int] = (0, 2, 5, 10),
    slippages: Iterable[float] = (0.0, 0.005, 0.01, 0.02),
    min_sample: int = 30,
) -> list[HypothesisResult]:
    eff_by_group = {(g.sport, g.market_family): g for g in scan_efficiency(conn)}
    quality_by_group = {(q.sport, q.market_family): q for q in assess_groups(conn)}

    rows = conn.execute(
        """
        SELECT
            b.bet_id, b.event_id, b.market_id, b.bookmaker_id, b.side,
            b.price_taken, b.price_close_fair, b.clv, b.pnl_units,
            b.captured_at, b.in_sample,
            e.sport, e.country, e.league, e.scheduled_at,
            mt.market_family, mt.market_name AS market_type, mt.period,
            m.line_bucket
        FROM bets b
        JOIN events e ON e.event_id = b.event_id
        JOIN markets m ON m.market_id = b.market_id
        JOIN market_types mt ON mt.market_type_id = m.market_type_id
        """
    ).fetchall()

    # bucket by (group_key, family, rule_label) — but we don't store rule_label
    # in `bets`, so we'll bucket by (group_key, captured_at, market_id) then
    # map back via a cache. Simpler: re-run rule labels from the hypotheses
    # table generated earlier — but signal_discovery doesn't write a rule
    # link to bets. So we bucket per (group_key) only and report the family
    # mix. To preserve hypothesis-level granularity, signal_discovery would
    # need a hypothesis_id on bets. For v0.1 we aggregate per group.

    by_group: dict[tuple, dict[str, list]] = {}
    for r in rows:
        gkey = (
            r["sport"], r["country"], r["league"],
            r["market_family"], r["market_type"],
            r["line_bucket"] or "none", r["period"] or "match",
            "mixed",
        )
        slot = by_group.setdefault(gkey, {"train_clv": [], "test_clv": [],
                                          "train_pnl": [], "test_pnl": [],
                                          "test_prices": [], "test_fair": []})
        clv = r["clv"]
        pnl = r["pnl_units"]
        if r["in_sample"]:
            if clv is not None and not math.isnan(clv):
                slot["train_clv"].append(float(clv))
            if pnl is not None and not math.isnan(pnl):
                slot["train_pnl"].append(float(pnl))
        else:
            if clv is not None and not math.isnan(clv):
                slot["test_clv"].append(float(clv))
            if pnl is not None and not math.isnan(pnl):
                slot["test_pnl"].append(float(pnl))
            if r["price_close_fair"] is not None and r["price_taken"] is not None:
                slot["test_prices"].append(float(r["price_taken"]))
                slot["test_fair"].append(float(r["price_close_fair"]))

    results: list[HypothesisResult] = []

    for gkey, slot in by_group.items():
        sport, country, league, family, mtype, lb, period, bg = gkey
        n_train = len(slot["train_clv"])
        n_test = len(slot["test_clv"])
        if n_test < min_sample and n_train < min_sample:
            continue

        train_clv_avg = _avg(slot["train_clv"])
        test_clv_avg = _avg(slot["test_clv"])
        train_roi_avg = _avg(slot["train_pnl"])
        test_roi_avg = _avg(slot["test_pnl"])
        pct_pos_clv = _pct_positive(slot["test_clv"])

        boot_p = bootstrap_p_value(slot["test_clv"], iterations=bootstrap_iterations) \
            if slot["test_clv"] else float("nan")
        perm_p = in_sample_vs_oos(
            slot["train_clv"], slot["test_clv"], iterations=permutation_iterations
        )

        # robustness: how does test_roi survive with delay/slippage?
        rob = _robustness(slot["test_pnl"], slot["test_prices"], slot["test_fair"],
                          execution_delays, slippages)

        eff = eff_by_group.get((sport, family))
        eff_score = market_efficiency_score(eff) if eff else 0.5
        inef_score = inefficiency_opportunity_score(eff) if eff else 0.5

        q = quality_by_group.get((sport, family))
        dq = data_trust_score(q) if q else 0.5

        overfit = overfit_risk_score(
            bets_test=n_test,
            train_clv=train_clv_avg,
            test_clv=test_clv_avg,
            permutation_p=perm_p,
            bootstrap_p=boot_p,
            league_concentration=0.0,  # TODO: compute per league
            n_hypotheses_tested=0,
        )

        components = {
            "clv_score": _clip01(0.5 + test_clv_avg * 5),
            "roi_score": _clip01(0.5 + test_roi_avg * 5),
            "robustness_score": rob,
            "data_trust_score": dq,
            "execution_feasibility_score": rob,  # robustness reused as proxy
            "overfit_risk_score": overfit,
        }
        final_score = final_opportunity_score(components, weights)

        status = _status_for(test_clv_avg, n_test, dq, eff_score, overfit)

        results.append(HypothesisResult(
            sport=sport, country=country, league=league,
            market_family=family, market_type=mtype, line_bucket=lb,
            period=period, bookmaker_group=bg,
            family="multi", rule_label="all_rules_combined",
            n_train=n_train, n_test=n_test,
            train_clv=train_clv_avg, test_clv=test_clv_avg,
            train_roi=train_roi_avg, test_roi=test_roi_avg,
            pct_pos_clv_test=pct_pos_clv,
            bootstrap_p_test_clv=boot_p, permutation_p=perm_p,
            robustness_score=rob, data_trust=dq,
            efficiency_score=eff_score, inefficiency_score=inef_score,
            overfit_risk=overfit,
            final_opportunity=final_score,
            status=status,
        ))

    # Multiple-testing correction
    rows_dict = [{
        "test_clv_p": r.bootstrap_p_test_clv,
        **r.__dict__,
    } for r in results]
    rows_adj = adjust(rows_dict, alpha=0.05)
    for r, adj in zip(results, rows_adj):
        if not adj.get("adjusted_significant", False) and r.status == "promising_research":
            r.status = "rejected_overfit_risk"

    # Persist updates to discovery_groups. Insert the row first so that any
    # group key not seen in the mapping pass still gets recorded.
    with conn:
        for r in results:
            conn.execute(
                """
                INSERT OR IGNORE INTO discovery_groups
                  (sport, country, league, market_family, market_type,
                   line_bucket, period, bookmaker_group, sample_size, status)
                VALUES (?,?,?,?,?,?,?,?,?, 'promising_research')
                """,
                (
                    r.sport, r.country, r.league,
                    r.market_family, r.market_type,
                    r.line_bucket, r.period, r.bookmaker_group,
                    r.n_train + r.n_test,
                ),
            )
            conn.execute(
                """
                UPDATE discovery_groups
                SET data_quality_score=?, efficiency_score=?, clv_score=?, roi_score=?,
                    robustness_score=?, overfit_risk_score=?, final_opportunity_score=?, status=?
                WHERE sport=? AND country=? AND league=?
                  AND market_family=? AND market_type=?
                  AND line_bucket=? AND period=? AND bookmaker_group=?
                """,
                (
                    r.data_trust, r.efficiency_score,
                    _none_if_nan(r.test_clv), _none_if_nan(r.test_roi),
                    r.robustness_score, r.overfit_risk, r.final_opportunity, r.status,
                    r.sport, r.country, r.league,
                    r.market_family, r.market_type,
                    r.line_bucket, r.period, r.bookmaker_group,
                ),
            )
            conn.execute(
                """
                INSERT INTO hypotheses
                  (discovery_group_id, family, rule_json, train_clv, train_roi,
                   test_clv, test_roi, bets_train, bets_test,
                   bootstrap_p, permutation_p, multiple_testing_p, final_status)
                SELECT discovery_group_id, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                FROM discovery_groups
                WHERE sport=? AND country=? AND league=?
                  AND market_family=? AND market_type=?
                  AND line_bucket=? AND period=? AND bookmaker_group=?
                """,
                (
                    r.family, r.rule_label,
                    _none_if_nan(r.train_clv), _none_if_nan(r.train_roi),
                    _none_if_nan(r.test_clv), _none_if_nan(r.test_roi),
                    r.n_train, r.n_test,
                    _none_if_nan(r.bootstrap_p_test_clv), _none_if_nan(r.permutation_p),
                    None, r.status,
                    r.sport, r.country, r.league,
                    r.market_family, r.market_type,
                    r.line_bucket, r.period, r.bookmaker_group,
                ),
            )
    return results


# -------------- helpers --------------

def _avg(xs):
    return (sum(xs) / len(xs)) if xs else float("nan")


def _pct_positive(xs):
    return (sum(1 for x in xs if x > 0) / len(xs)) if xs else float("nan")


def _none_if_nan(x):
    if x is None:
        return None
    try:
        if math.isnan(float(x)):
            return None
    except (TypeError, ValueError):
        return None
    return float(x)


def _clip01(x):
    if x != x:  # NaN
        return 0.5
    return max(0.0, min(1.0, x))


def _robustness(pnls, prices, fairs, delays, slippages):
    """Crude robustness proxy: penalise if a small slippage flips ROI sign."""
    if not pnls:
        return 0.0
    base = sum(pnls) / len(pnls)
    if not prices or not fairs:
        return _clip01(0.5 + base * 5)
    pass_count = 0
    total = 0
    for slip in slippages:
        adjusted = []
        for p, fp, raw in zip(prices, fairs, pnls):
            adj_price = p * (1 - slip)
            adjusted_pnl = (adj_price - 1) if raw > 0 else -1
            adjusted.append(adjusted_pnl)
        roi = sum(adjusted) / len(adjusted)
        total += 1
        if roi >= 0:
            pass_count += 1
    return pass_count / max(1, total)


def _status_for(test_clv, n_test, data_trust, eff_score, overfit):
    if n_test < 30:
        return "rejected_insufficient_data"
    if data_trust < 0.4:
        return "rejected_insufficient_data"
    if eff_score > 0.85:
        return "rejected_too_efficient"
    if overfit > 0.7:
        return "rejected_overfit_risk"
    if test_clv == test_clv and test_clv > 0.005:
        if overfit < 0.5:
            return "ready_for_shadow"
        return "promising_research"
    return "promising_research"
