# Odds Movement Edge Discovery Lab (`football_edge_lite`)

Multi-sport, multi-market scanner that ranks where pre-event odds movements
look most exploitable. The package name is kept for legacy compatibility —
the project is no longer specific to football.

> The goal is not to prove that any one market works.  
> The goal is to discover *where* odds-movement signals are most exploitable,
> validate them with walk-forward + bootstrap + permutation, and reject the
> rest.

## Quick start

```bash
# 1. install
pip install -e .[dev]

# 2. run the full pipeline on synthetic data (creates var/discovery.sqlite +
#    var/reports/discovery_report.html + var/bundles/*.json)
python -m football_edge_lite run-discovery-pipeline --fresh

# 3. open the report
open var/reports/discovery_report.html  # macOS, or your preferred viewer
```

Sub-commands:

| Command | Phase | What it does |
|---|---|---|
| `init-db` | — | Initialise an empty SQLite database |
| `ingest [--source synthetic\|csv]` | 0 | Ingest events / markets / snapshots / results |
| `map-markets` | 1 | Enumerate every (sport, league, market_family, line, period) cell |
| `scan-efficiency` | 2 | Compute efficiency proxies per group |
| `discover-signals` | 3 | Run all configured signal families on every market |
| `split-walk-forward` | 3.5 | Tag bets in/out-of-sample by event date + embargo |
| `rank-opportunities` | 4 | Score & rank groups; apply BH multiple-testing correction |
| `freeze-candidate [--candidate-id N]` | 4 | Freeze a chosen / top-N hypothesis |
| `discovery-report` | 4 | Render `discovery_report.html` |
| `run-discovery-pipeline [--fresh]` | all | Run all of the above end-to-end |

## How the discovery loop works

```
ingest ──► map-markets ──► scan-efficiency ──► discover-signals
                                                       │
                                              ┌────────┴────────┐
                                              ▼                 ▼
                                         walk-forward      settle bets
                                              │                 │
                                              ▼                 ▼
                                       rank-opportunities ──► freeze-candidate
                                              │
                                              ▼
                                      discovery_report.html
```

* **Anti-leakage** — signals only ever see snapshots strictly before the
  closing snapshot of each market. CLV is computed against the consensus
  closing line, never against the snapshot the signal acted on. Walk-forward
  splits use event `scheduled_at` plus an embargo gap.
* **Multiple testing** — every group's out-of-sample CLV gets a bootstrap
  p-value; we apply Benjamini–Hochberg before promoting a group from
  `promising_research` to `ready_for_shadow`.
* **Conservative defaults everywhere** — undecidable cases are tagged
  `rejected_*` instead of asking you a question. The report records the
  tag.

## Schema (SQLite)

* `sports`, `leagues`, `bookmakers`, `market_types`, `events`, `markets`,
  `odds_snapshots`, `results` — raw facts. Schema is loose enough to ingest
  any sport / market.
* `discovery_groups` — one row per (sport, country, league, market_family,
  market_type, line_bucket, period, bookmaker_group). All scores live here.
* `hypotheses` — per-rule aggregates with bootstrap & permutation p-values.
* `bets` — every bet a signal emitted, with `clv` and `pnl_units`.
* `frozen_candidates` — explicit research log of frozen hypotheses.

## Signal families implemented in v0.1

* `steam_move` — sharp, multi-book consensus shift in a short window.
* `sharp_leads_soft` — sharp consensus moves before soft consensus does.
* `stale_odds` — single book offering a price markedly off the consensus.
* `consensus_confirmation` — monotonic consensus drift across snapshots.
* `reverse_line_movement` — soft books drift one way, sharp books the other.
* `odds_drift` — pure continuation of a monotonic drift.
* `late_correction` — sharp moves only in the very last snapshots.

Each family emits a *grid* of parameterised hypotheses; the grid size is
capped by `discovery.max_hypotheses_per_family` so multiple-testing
correction stays tractable.

## Status taxonomy

* `rejected_insufficient_data`
* `rejected_too_efficient`
* `rejected_too_noisy`
* `rejected_overfit_risk`
* `promising_research`
* `ready_for_shadow`
* `frozen_candidate`

## What v0.1 deliberately does NOT claim

* It does **not** know that any market is profitable. The synthetic data
  ships with mild planted inefficiencies on a couple of (sport, family)
  combos so you can verify the pipeline can rank them — but real edge
  must come from real data.
* It does **not** decide your bets for you. It produces ranked
  candidates with explicit caveats.
* It does **not** model in-play, exchange-only mass arbitrage, or
  bookie-specific limits. The execution feasibility score is a slippage
  & delay sensitivity proxy, not a market-impact model.

## Running the tests

```bash
pip install -e .[dev]
pytest -q
```

The tests cover:

* end-to-end pipeline smoke (`tests/test_smoke.py`)
* market mapping (`tests/test_market_mapper.py`)
* CLV / devig math (`tests/test_clv.py`)
* signal families don't crash (`tests/test_signals.py`)
* anti-leakage invariants (`tests/test_anti_leakage.py`)
