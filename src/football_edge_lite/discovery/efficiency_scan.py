"""Phase 2 — Efficiency scan.

For every discovery group, compute proxies for market efficiency:

* mean opening-to-closing absolute drift (small ⇒ efficient)
* mean cross-book dispersion at a given snapshot (small ⇒ efficient)
* fraction of snapshots that look "stale" relative to the consensus
* speed of convergence (how quickly all books align with the closing line)
* mean closing-line overround

Those proxies feed ``scoring.market_efficiency`` and ``scoring.opportunity_score``.
"""

from __future__ import annotations

import math
import sqlite3
from collections import defaultdict
from dataclasses import dataclass

from football_edge_lite.utils.odds import devig_proportional


@dataclass
class GroupEfficiency:
    sport: str
    country: str
    league: str
    market_family: str
    market_type: str
    line_bucket: str
    period: str
    bookmaker_group: str
    n_events: int
    avg_open_close_drift: float    # absolute change in fair prob, averaged
    avg_dispersion: float          # avg stdev across books at the same snapshot
    stale_ratio: float             # fraction of (event,book) cells with stale offer
    avg_overround_close: float     # closing line book margin, average


def _stdev(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def scan_efficiency(conn: sqlite3.Connection, stale_threshold: float = 0.01) -> list[GroupEfficiency]:
    rows = conn.execute(
        """
        SELECT
            e.event_id, e.sport, e.country, e.league,
            mt.market_family, mt.market_name AS market_type, mt.period,
            m.market_id, m.line_bucket,
            b.bookmaker_id, b.tier,
            s.captured_at, s.side, s.price, s.is_opening, s.is_closing
        FROM events e
        JOIN markets m ON m.event_id = e.event_id
        JOIN market_types mt ON mt.market_type_id = m.market_type_id
        JOIN odds_snapshots s ON s.market_id = m.market_id
        JOIN bookmakers b ON b.bookmaker_id = s.bookmaker_id
        ORDER BY m.market_id, s.captured_at
        """
    ).fetchall()

    # Bucket per (group, event, market) → snapshots
    by_market: dict[tuple, dict] = defaultdict(lambda: {"snaps": []})
    for r in rows:
        bg = "sharp_or_exchange" if r["tier"] in ("sharp", "exchange") else "soft"
        key = (
            r["sport"], r["country"], r["league"],
            r["market_family"], r["market_type"],
            r["line_bucket"] or "none", r["period"] or "match",
            bg,
            r["market_id"],
        )
        by_market[key]["snaps"].append(r)

    # Aggregate per group key
    group_acc: dict[tuple, dict] = defaultdict(lambda: {
        "drifts": [], "dispersions": [], "stale": 0, "stale_total": 0,
        "overrounds": [], "events": set(),
    })

    for mkey, payload in by_market.items():
        snaps = payload["snaps"]
        # group key (without market_id)
        gkey = mkey[:-1]
        # group by captured_at
        by_time: dict[str, list] = defaultdict(list)
        for s in snaps:
            by_time[s["captured_at"]].append(s)

        # opening fair vs closing fair (for the home/over side, devigged consensus)
        opening_fair = _consensus_fair_at(snaps, "is_opening")
        closing_fair = _consensus_fair_at(snaps, "is_closing")
        if opening_fair and closing_fair:
            primary_side = next(iter(opening_fair))
            drift = abs(opening_fair.get(primary_side, float("nan")) -
                        closing_fair.get(primary_side, float("nan")))
            if not math.isnan(drift):
                group_acc[gkey]["drifts"].append(drift)

        # closing overround
        for ts, slist in by_time.items():
            if not any(s["is_closing"] for s in slist):
                continue
            per_book: dict[int, dict[str, float]] = defaultdict(dict)
            for s in slist:
                per_book[s["bookmaker_id"]][s["side"]] = s["price"]
            for prices in per_book.values():
                inv = sum(1 / p for p in prices.values() if p > 1.0)
                if inv > 0:
                    group_acc[gkey]["overrounds"].append(inv - 1.0)

        # cross-book dispersion (per snapshot fair prob stdev across books)
        # and stale ratio (book deviates from consensus by > threshold)
        for ts, slist in by_time.items():
            per_book: dict[int, dict[str, float]] = defaultdict(dict)
            for s in slist:
                per_book[s["bookmaker_id"]][s["side"]] = s["price"]
            consensus = _devig_consensus(per_book.values())
            if not consensus:
                continue
            primary_side = next(iter(consensus))
            book_fairs = []
            for prices in per_book.values():
                fair = devig_proportional(prices)
                v = fair.get(primary_side, float("nan"))
                if not math.isnan(v):
                    book_fairs.append(v)
                    group_acc[gkey]["stale_total"] += 1
                    if abs(v - consensus[primary_side]) > stale_threshold:
                        group_acc[gkey]["stale"] += 1
            if len(book_fairs) >= 2:
                group_acc[gkey]["dispersions"].append(_stdev(book_fairs))

        group_acc[gkey]["events"].add(snaps[0]["event_id"])

    out: list[GroupEfficiency] = []
    for gkey, acc in group_acc.items():
        sport, country, league, family, mtype, lb, period, bg = gkey
        n = len(acc["events"])
        out.append(GroupEfficiency(
            sport=sport, country=country, league=league,
            market_family=family, market_type=mtype,
            line_bucket=lb, period=period, bookmaker_group=bg,
            n_events=n,
            avg_open_close_drift=(sum(acc["drifts"]) / len(acc["drifts"])) if acc["drifts"] else 0.0,
            avg_dispersion=(sum(acc["dispersions"]) / len(acc["dispersions"])) if acc["dispersions"] else 0.0,
            stale_ratio=(acc["stale"] / acc["stale_total"]) if acc["stale_total"] else 0.0,
            avg_overround_close=(sum(acc["overrounds"]) / len(acc["overrounds"])) if acc["overrounds"] else 0.0,
        ))
    return out


def _consensus_fair_at(snaps: list, flag: str) -> dict[str, float]:
    per_book: dict[int, dict[str, float]] = defaultdict(dict)
    for s in snaps:
        if s[flag]:
            per_book[s["bookmaker_id"]][s["side"]] = s["price"]
    return _devig_consensus(per_book.values())


def _devig_consensus(per_book) -> dict[str, float]:
    acc: dict[str, list[float]] = defaultdict(list)
    for prices in per_book:
        if not prices:
            continue
        fair = devig_proportional(prices)
        for s, p in fair.items():
            if not math.isnan(p):
                acc[s].append(p)
    return {s: sum(v) / len(v) for s, v in acc.items() if v}
