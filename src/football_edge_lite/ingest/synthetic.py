"""Synthetic data generator.

The point is to give the pipeline something realistic to chew on without
external dependencies. We generate:

* Events per (sport, league)
* A realistic set of market types per sport
* Multiple bookmakers with different tiers and overrounds
* Multiple snapshots per market spanning opening → closing
* Ground-truth winners stored in ``results.extras_json["winners"]``

We *plant* mild inefficiencies into selected (sport, market_family) groups
so that the discovery pipeline can demonstrate it can find them. The
strength is small enough that broad market scans won't trivially flag every
group as edge-rich. The goal is not to "win" — it's to verify that the
discovery machine can separate planted signal from noise.
"""

from __future__ import annotations

import json
import math
import random
from datetime import datetime, timedelta
from typing import Any, Mapping

from football_edge_lite import storage
from football_edge_lite.ingest.base import BaseImporter
from football_edge_lite.utils.odds import line_bucket


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def _winner_key(family: str, name: str, period: str, line: float | None) -> str:
    return f"{family}|{name}|{period}|{'' if line is None else f'{line:.2f}'}"


class SyntheticImporter(BaseImporter):
    name = "synthetic"

    def run(self) -> dict[str, int]:
        s_cfg: Mapping[str, Any] = (self.config.get("ingest", {}).get("synthetic", {}) or {})
        rng = random.Random(int(s_cfg.get("seed", 17)))
        n_events = int(s_cfg.get("n_events_per_league", 200))
        sports_leagues = list(s_cfg.get("sports_leagues", []))
        markets_per_sport: Mapping[str, list[Mapping[str, Any]]] = s_cfg.get("markets_per_sport", {})
        bookmakers = list(s_cfg.get("bookmakers", []))
        snapshots_per_event = int(s_cfg.get("snapshots_per_event", 10))
        injects = list(s_cfg.get("inject_inefficiency", []))

        inefficiency_lookup = {(i["sport"], i["market_family"]): float(i["strength"]) for i in injects}

        counts = {"events": 0, "markets": 0, "snapshots": 0, "results": 0}

        with storage.transaction(self.conn):
            book_meta: list[tuple[int, str, str, float]] = []
            for b in bookmakers:
                bid = storage.upsert_bookmaker(self.conn, b["name"], b.get("tier", "soft"))
                book_meta.append((bid, b["name"], b.get("tier", "soft"), float(b.get("baseline_margin", 0.05))))

            for sport_cfg in sports_leagues:
                sport = sport_cfg["sport"]
                country = sport_cfg["country"]
                league = sport_cfg["league"]
                tier = sport_cfg.get("tier", "unknown")
                storage.upsert_sport(self.conn, sport)
                storage.upsert_league(self.conn, sport, country, league, tier)

                # market types for this sport
                mt_cfgs = list(markets_per_sport.get(sport, []))
                mt_cache: list[tuple[int, Mapping[str, Any]]] = []
                for mt in mt_cfgs:
                    mtid = storage.upsert_market_type(
                        self.conn,
                        sport=sport,
                        market_family=mt["family"],
                        market_name=mt["name"],
                        period=mt.get("period", "match"),
                        participant_scope=mt.get("scope", "match"),
                        is_main_market=bool(mt.get("main", False)),
                        is_derivative_market=bool(mt.get("derivative", False)),
                    )
                    mt_cache.append((mtid, mt))

                base_dt = datetime(2023, 8, 1, 19, 0, 0)
                for ev_idx in range(n_events):
                    scheduled = base_dt + timedelta(days=ev_idx, hours=rng.randint(-3, 3))
                    home = f"{league}_team_{rng.randint(1, 30)}"
                    away = f"{league}_team_{rng.randint(31, 60)}"
                    if home == away:
                        away = f"{league}_team_{(rng.randint(31, 60) + 1) % 60 or 1}"
                    ext_id = f"{sport}|{country}|{league}|{ev_idx:05d}"
                    eid = storage.upsert_event(
                        self.conn, ext_id, sport, country, league, _stamp(scheduled), home, away,
                    )
                    counts["events"] += 1

                    winners: dict[str, str] = {}

                    for mtid, mt in mt_cache:
                        family = mt["family"]
                        name = mt["name"]
                        period = mt.get("period", "match")
                        line = mt.get("line")
                        line = float(line) if line is not None else None

                        sides = self._sides_for(family, mt.get("scope", "match"))
                        true_probs = self._sample_true_probs(family, sides, rng)

                        # Choose actual winner based on true_probs
                        winner = self._sample_winner(sides, true_probs, rng)
                        winners[_winner_key(family, name, period, line)] = winner

                        m_id = storage.upsert_market(
                            self.conn, eid, mtid, line, line_bucket(line),
                        )
                        counts["markets"] += 1

                        injected_strength = inefficiency_lookup.get((sport, family), 0.0)

                        # Build snapshots
                        # Snapshots span from -72h before kickoff up to t-2min.
                        # Opening prices are a noisy estimate; they converge towards
                        # the closing fair (which we set as true_probs after a small
                        # adjustment so the closing line is informationally efficient
                        # except where we plant an inefficiency).
                        closing_fair = dict(true_probs)
                        # closing line drift: very small noise
                        closing_fair = self._noise_probs(closing_fair, sigma=0.005, rng=rng)

                        # opening fair: deviates from closing fair (this is where
                        # there's something to capture). The deviation magnitude
                        # is amplified for injected (sport, family).
                        opening_fair = self._noise_probs(closing_fair, sigma=0.02 + injected_strength, rng=rng)

                        # produce monotonic-ish path from opening to closing
                        n_snaps = snapshots_per_event
                        # opening at -48h, closing at -2min
                        ts0 = scheduled - timedelta(hours=48)
                        ts1 = scheduled - timedelta(minutes=2)
                        for s_idx in range(n_snaps):
                            frac = s_idx / max(1, n_snaps - 1)
                            captured_at = ts0 + (ts1 - ts0) * frac
                            interp = {
                                k: opening_fair[k] * (1 - frac) + closing_fair[k] * frac
                                for k in sides
                            }
                            # per-snapshot noise
                            interp = self._noise_probs(interp, sigma=0.01, rng=rng)

                            for bid, _bname, btier, base_margin in book_meta:
                                # margin is bookmaker-specific + small jitter
                                margin = base_margin + rng.uniform(-0.005, 0.005)
                                # tier modifies *latency*: soft books lag towards
                                # the early opening fair on their first snapshots
                                lag = 0.0
                                if btier == "soft":
                                    lag = max(0.0, 0.30 - 0.30 * frac)
                                if btier == "exchange":
                                    lag = -0.05 * (1 - frac)
                                book_probs = {
                                    k: interp[k] * (1 - lag) + opening_fair[k] * lag
                                    for k in sides
                                }
                                # apply margin (overround)
                                total = sum(book_probs.values())
                                if total <= 0:
                                    continue
                                # normalize, then add overround
                                normed = {k: v / total for k, v in book_probs.items()}
                                with_margin = {k: v * (1 + margin) for k, v in normed.items()}

                                for side in sides:
                                    p = max(min(with_margin[side], 0.95), 0.02)
                                    price = round(1.0 / p, 3)
                                    storage.insert_snapshots(self.conn, [{
                                        "market_id": m_id,
                                        "bookmaker_id": bid,
                                        "captured_at": _stamp(captured_at),
                                        "side": side,
                                        "price": price,
                                        "is_opening": s_idx == 0,
                                        "is_closing": s_idx == n_snaps - 1,
                                    }])
                                    counts["snapshots"] += 1

                    storage.upsert_result(
                        self.conn, eid,
                        score_home=None, score_away=None,
                        extras_json=json.dumps({"winners": winners}),
                    )
                    counts["results"] += 1
        return counts

    # ------------- helpers -------------

    def _sides_for(self, family: str, scope: str) -> tuple[str, ...]:
        if family in ("totals", "team_prop", "player_prop"):
            return ("over", "under")
        if family in ("spread", "asian_handicap"):
            return ("home", "away")
        if family in ("corners", "cards"):
            return ("over", "under")
        if family == "set":
            return ("home", "away")
        if family == "period":
            return ("over", "under")
        # moneyline default — football has draw, others don't
        if scope == "match":
            return ("home", "draw", "away")
        return ("home", "away")

    def _sample_true_probs(
        self, family: str, sides: tuple[str, ...], rng: random.Random
    ) -> dict[str, float]:
        if "draw" in sides:
            ph = rng.uniform(0.30, 0.55)
            pa = rng.uniform(0.20, 0.50)
            pd = max(0.05, 1.0 - ph - pa)
            total = ph + pd + pa
            return {"home": ph / total, "draw": pd / total, "away": pa / total}
        if sides == ("over", "under"):
            po = rng.uniform(0.40, 0.60)
            return {"over": po, "under": 1 - po}
        if sides == ("home", "away"):
            ph = rng.uniform(0.35, 0.65)
            return {"home": ph, "away": 1 - ph}
        # fallback uniform
        return {s: 1 / len(sides) for s in sides}

    def _sample_winner(
        self, sides: tuple[str, ...], probs: Mapping[str, float], rng: random.Random
    ) -> str:
        r = rng.random()
        cum = 0.0
        for s in sides:
            cum += probs[s]
            if r <= cum:
                return s
        return sides[-1]

    def _noise_probs(
        self, probs: Mapping[str, float], sigma: float, rng: random.Random
    ) -> dict[str, float]:
        # Logit noise then renormalize to keep probs valid
        eps = 1e-6
        logits = {k: math.log(max(eps, min(1 - eps, v)) / max(eps, 1 - max(eps, min(1 - eps, v))))
                  for k, v in probs.items()}
        for k in logits:
            logits[k] += rng.gauss(0.0, sigma * 5)  # sigma scaled into logit space
        # convert back via softmax-style
        unnorm = {k: math.exp(v) for k, v in logits.items()}
        total = sum(unnorm.values())
        return {k: v / total for k, v in unnorm.items()}
