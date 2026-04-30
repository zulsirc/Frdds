"""Discovery Lab CLI.

Run ``python -m football_edge_lite --help`` for the full command list."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from football_edge_lite import storage
from football_edge_lite.config import cfg_get, load_config
from football_edge_lite.discovery import (
    candidate_freezer, market_mapper, opportunity_ranking, signal_discovery,
)
from football_edge_lite.discovery.efficiency_scan import scan_efficiency
from football_edge_lite.ingest.csv_importer import CSVImporter
from football_edge_lite.ingest.synthetic import SyntheticImporter
from football_edge_lite.reports import discovery_report
from football_edge_lite.validation.walk_forward import build_split, tag_bets_in_sample

# ----------------- helpers -----------------


def _open_db(cfg: Mapping[str, Any]):
    db_path = cfg_get(cfg, "storage.database_path", "var/discovery.sqlite")
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = storage.connect(db_path)
    storage.init_schema(conn)
    return conn, db_path


def _say(label: str, payload: Any = None):
    if payload is None:
        print(f"[discovery] {label}")
    else:
        print(f"[discovery] {label}: {json.dumps(payload, default=str)}")


# ----------------- subcommands -----------------


def cmd_init_db(args, cfg):
    conn, db_path = _open_db(cfg)
    _say("initialised", {"db_path": db_path})
    conn.close()
    return 0


def cmd_ingest(args, cfg):
    conn, _ = _open_db(cfg)
    source = (args.source or cfg_get(cfg, "ingest.source", "synthetic")).lower()
    if source == "synthetic":
        rep = SyntheticImporter(conn, cfg).run()
    elif source == "csv":
        rep = CSVImporter(conn, cfg).run()
    else:
        print(f"unknown ingest source: {source}", file=sys.stderr)
        return 2
    _say("ingest done", rep)
    conn.close()
    return 0


def cmd_map_markets(args, cfg):
    conn, _ = _open_db(cfg)
    summary = market_mapper.map_markets(conn)
    _say("market mapping done", {"n_groups": summary["n_groups"]})
    out_dir = Path(cfg_get(cfg, "storage.bundle_dir", "var/bundles"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "mapping_summary.json").write_text(
        json.dumps(summary, indent=2, default=str), encoding="utf-8"
    )
    conn.close()
    return 0


def cmd_scan_efficiency(args, cfg):
    conn, _ = _open_db(cfg)
    eff = scan_efficiency(conn, stale_threshold=cfg_get(cfg, "efficiency_scan.stale_odds_threshold_pct", 0.01))
    _say("efficiency scan done", {"n_groups": len(eff)})
    out_dir = Path(cfg_get(cfg, "storage.bundle_dir", "var/bundles"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "efficiency_scan.json").write_text(
        json.dumps([g.__dict__ for g in eff], indent=2, default=str), encoding="utf-8"
    )
    conn.close()
    return 0


def cmd_discover_signals(args, cfg):
    conn, _ = _open_db(cfg)
    families = cfg_get(cfg, "signals.families", []) or []
    if not families:
        print("no signal families configured", file=sys.stderr)
        conn.close()
        return 2
    max_h = cfg_get(cfg, "discovery.max_hypotheses_per_family", 100)
    rep = signal_discovery.run_signal_discovery(conn, families, max_hypotheses_per_family=max_h)
    _say("signal discovery done", {"n_bets": rep["n_bets"], "n_hyp_runs": rep["n_hypothesis_runs"]})
    out_dir = Path(cfg_get(cfg, "storage.bundle_dir", "var/bundles"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "signal_aggregates.json").write_text(
        json.dumps(rep["aggregates"], indent=2, default=str), encoding="utf-8"
    )
    conn.close()
    return 0


def cmd_split_walk_forward(args, cfg):
    conn, _ = _open_db(cfg)
    split = build_split(
        conn,
        train_months=cfg_get(cfg, "validation.train_months", 18),
        test_months=cfg_get(cfg, "validation.test_months", 6),
        embargo_days=cfg_get(cfg, "validation.embargo_days", 7),
    )
    if not split:
        print("no events to split — run ingest first", file=sys.stderr)
        conn.close()
        return 2
    rep = tag_bets_in_sample(conn, split)
    _say("walk-forward split", {
        "train": [split.train_start.isoformat(), split.train_end.isoformat()],
        "test": [split.test_start.isoformat(), split.test_end.isoformat()],
        **rep,
    })
    conn.close()
    return 0


def cmd_rank_opportunities(args, cfg):
    conn, _ = _open_db(cfg)
    weights = cfg_get(cfg, "ranking.weights", {}) or {}
    delays = cfg_get(cfg, "execution_assumptions.execution_delay_minutes", [0]) or [0]
    slip = cfg_get(cfg, "execution_assumptions.slippage_pct", [0.0]) or [0.0]
    boot_iters = cfg_get(cfg, "validation.bootstrap_iterations", 2000)
    perm_iters = 2000 if cfg_get(cfg, "validation.permutation_tests", True) else 0
    results = opportunity_ranking.rank_opportunities(
        conn, weights=weights,
        bootstrap_iterations=boot_iters, permutation_iterations=perm_iters,
        execution_delays=delays, slippages=slip,
    )
    _say("ranking done", {"n_results": len(results)})
    out_dir = Path(cfg_get(cfg, "storage.bundle_dir", "var/bundles"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "ranking.json").write_text(
        json.dumps([r.__dict__ for r in results], indent=2, default=str), encoding="utf-8"
    )
    conn.close()
    return 0


def cmd_freeze_candidate(args, cfg):
    conn, _ = _open_db(cfg)
    if args.candidate_id is None:
        ids = candidate_freezer.auto_freeze_top(conn, max_candidates=args.max or 3)
        _say("auto-frozen", {"candidate_ids": ids})
    else:
        cid = candidate_freezer.freeze_candidate(
            conn, args.candidate_id,
            rationale=args.rationale or "manual freeze",
            train_period=args.train_period or "auto",
            test_period=args.test_period or "auto",
            risks=args.risks or "see report",
        )
        _say("frozen", {"candidate_id": cid})
    conn.close()
    return 0


def cmd_discovery_report(args, cfg):
    conn, _ = _open_db(cfg)
    out = cfg_get(cfg, "storage.report_path", "var/reports/discovery_report.html")
    p = discovery_report.render(conn, out, pipeline_meta={"generated_by": "cli"})
    _say("report rendered", {"path": str(p)})
    conn.close()
    return 0


def cmd_run_pipeline(args, cfg):
    if args.fresh:
        db_path = cfg_get(cfg, "storage.database_path", "var/discovery.sqlite")
        storage.reset_database(db_path)
    conn, db_path = _open_db(cfg)
    started = datetime.utcnow()

    # 1. ingest
    source = (args.source or cfg_get(cfg, "ingest.source", "synthetic")).lower()
    if source == "synthetic":
        ingest_rep = SyntheticImporter(conn, cfg).run()
    else:
        ingest_rep = CSVImporter(conn, cfg).run()
    _say("step 1/8 ingest", ingest_rep)

    # 2. data quality + market mapping (handles normalize)
    mapping_summary = market_mapper.map_markets(conn)
    _say("step 2/8 mapping", {"n_groups": mapping_summary["n_groups"]})

    # 3. efficiency scan
    eff = scan_efficiency(conn, stale_threshold=cfg_get(cfg, "efficiency_scan.stale_odds_threshold_pct", 0.01))
    _say("step 3/8 efficiency", {"n_groups": len(eff)})

    # 4. signal discovery
    families = cfg_get(cfg, "signals.families", []) or []
    sig_rep = signal_discovery.run_signal_discovery(
        conn, families, max_hypotheses_per_family=cfg_get(cfg, "discovery.max_hypotheses_per_family", 100),
    )
    _say("step 4/8 signal-discovery", {"n_bets": sig_rep["n_bets"]})

    # 5. walk-forward split
    split = build_split(
        conn,
        train_months=cfg_get(cfg, "validation.train_months", 18),
        test_months=cfg_get(cfg, "validation.test_months", 6),
        embargo_days=cfg_get(cfg, "validation.embargo_days", 7),
    )
    if split:
        wf_rep = tag_bets_in_sample(conn, split)
        _say("step 5/8 walk-forward", wf_rep)
    else:
        _say("step 5/8 walk-forward skipped (no events)")

    # 6. ranking + multiple-testing correction
    weights = cfg_get(cfg, "ranking.weights", {}) or {}
    results = opportunity_ranking.rank_opportunities(
        conn, weights=weights,
        bootstrap_iterations=cfg_get(cfg, "validation.bootstrap_iterations", 2000),
        permutation_iterations=2000 if cfg_get(cfg, "validation.permutation_tests", True) else 0,
        execution_delays=cfg_get(cfg, "execution_assumptions.execution_delay_minutes", [0]) or [0],
        slippages=cfg_get(cfg, "execution_assumptions.slippage_pct", [0.0]) or [0.0],
    )
    _say("step 6/8 ranking", {"n_results": len(results)})

    # 7. auto-freeze top candidates (defensive default; spec wants minimal manual intervention)
    frozen_ids = candidate_freezer.auto_freeze_top(conn, max_candidates=3)
    _say("step 7/8 freezer", {"frozen_ids": frozen_ids})

    # 8. discovery report
    out = cfg_get(cfg, "storage.report_path", "var/reports/discovery_report.html")
    p = discovery_report.render(
        conn, out,
        mapping_summary=mapping_summary,
        pipeline_meta={
            "started": started.isoformat(timespec="seconds"),
            "finished": datetime.utcnow().isoformat(timespec="seconds"),
            "ingest_source": source,
            "config_path": args.config,
        },
    )
    _say("step 8/8 report", {"path": str(p)})

    bundle_dir = Path(cfg_get(cfg, "storage.bundle_dir", "var/bundles"))
    bundle_dir.mkdir(parents=True, exist_ok=True)
    (bundle_dir / "ranking.json").write_text(
        json.dumps([r.__dict__ for r in results], indent=2, default=str), encoding="utf-8"
    )

    conn.close()
    return 0


# ----------------- argument parser -----------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="football_edge_lite",
        description="Odds Movement Edge Discovery Lab",
    )
    parser.add_argument("--config", default="configs/discovery.yaml",
                        help="Path to discovery YAML.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-db", help="Initialise an empty database at the configured path.")

    p_in = sub.add_parser("ingest", help="Ingest data (defaults to ingest.source from config).")
    p_in.add_argument("--source", choices=["synthetic", "csv"], help="Override source.")

    sub.add_parser("map-markets", help="Phase 1 — map markets and groups.")
    sub.add_parser("scan-efficiency", help="Phase 2 — measure market efficiency proxies.")
    sub.add_parser("discover-signals", help="Phase 3 — run all configured signal families.")
    sub.add_parser("split-walk-forward", help="Tag bets as in-sample / out-of-sample.")
    sub.add_parser("rank-opportunities", help="Score and rank discovery groups.")

    p_fc = sub.add_parser("freeze-candidate", help="Freeze a candidate hypothesis.")
    p_fc.add_argument("--candidate-id", type=int, default=None,
                      help="Hypothesis id to freeze. If omitted, top N are auto-frozen.")
    p_fc.add_argument("--max", type=int, default=3, help="Max candidates to auto-freeze.")
    p_fc.add_argument("--rationale", type=str, default=None)
    p_fc.add_argument("--train-period", type=str, default=None)
    p_fc.add_argument("--test-period", type=str, default=None)
    p_fc.add_argument("--risks", type=str, default=None)

    sub.add_parser("discovery-report", help="Render the HTML discovery report.")

    p_run = sub.add_parser("run-discovery-pipeline",
                           help="Run the full pipeline: ingest → mapping → efficiency → signals → split → rank → freeze → report.")
    p_run.add_argument("--source", choices=["synthetic", "csv"], help="Override ingest source.")
    p_run.add_argument("--fresh", action="store_true",
                       help="Drop the existing database and rebuild.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = load_config(args.config)

    dispatch = {
        "init-db": cmd_init_db,
        "ingest": cmd_ingest,
        "map-markets": cmd_map_markets,
        "scan-efficiency": cmd_scan_efficiency,
        "discover-signals": cmd_discover_signals,
        "split-walk-forward": cmd_split_walk_forward,
        "rank-opportunities": cmd_rank_opportunities,
        "freeze-candidate": cmd_freeze_candidate,
        "discovery-report": cmd_discovery_report,
        "run-discovery-pipeline": cmd_run_pipeline,
    }
    fn = dispatch[args.cmd]
    return fn(args, cfg)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
