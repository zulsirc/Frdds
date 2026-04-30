"""Discovery HTML report generator.

The report intentionally does not try to be pretty. It shows what was
analysed, what was rejected, and where the system thinks there might be
something worth chasing — with all the caveats."""

from __future__ import annotations

import html
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping


def _h(s: Any) -> str:
    return html.escape("" if s is None else str(s))


def _fmt(x: Any, p: int = 4) -> str:
    if x is None:
        return "—"
    try:
        f = float(x)
    except (TypeError, ValueError):
        return _h(x)
    if f != f:  # NaN
        return "—"
    return f"{f:.{p}f}"


def _table(headers: Iterable[str], rows: Iterable[Iterable[Any]]) -> str:
    th = "".join(f"<th>{_h(h)}</th>" for h in headers)
    body = []
    for r in rows:
        body.append("<tr>" + "".join(f"<td>{_h(c)}</td>" for c in r) + "</tr>")
    return f'<table><thead><tr>{th}</tr></thead><tbody>{"".join(body)}</tbody></table>'


CSS = """
body { font-family: -apple-system, BlinkMacSystemFont, system-ui, sans-serif; padding: 1.5rem;
       max-width: 1100px; margin: 0 auto; color: #222; }
h1, h2, h3 { line-height: 1.2; }
table { border-collapse: collapse; width: 100%; margin: 0.5rem 0 1.5rem; font-size: 0.9rem; }
th, td { border: 1px solid #ddd; padding: 4px 8px; text-align: left; vertical-align: top; }
th { background: #f5f5f5; }
.subtle { color: #666; font-size: 0.85rem; }
.warn  { background: #fff7e6; border: 1px solid #f0c36d; padding: 0.75rem; margin: 0.5rem 0; border-radius: 4px; }
.bad   { background: #ffe5e5; border: 1px solid #f0a0a0; padding: 0.75rem; margin: 0.5rem 0; border-radius: 4px; }
.ok    { background: #e8f5e9; border: 1px solid #99c89c; padding: 0.75rem; margin: 0.5rem 0; border-radius: 4px; }
code { background: #f5f5f5; padding: 1px 5px; border-radius: 3px; }
.kvs { display: grid; grid-template-columns: 220px 1fr; row-gap: 4px; column-gap: 12px; }
.kvs > div:nth-child(odd) { color: #666; }
"""


def render(conn: sqlite3.Connection, output_path: str | Path, mapping_summary: Mapping[str, Any] | None = None,
           pipeline_meta: Mapping[str, Any] | None = None) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    groups = conn.execute(
        """
        SELECT * FROM discovery_groups
        ORDER BY (final_opportunity_score IS NULL), final_opportunity_score DESC
        """
    ).fetchall()

    n_total = len(groups)
    by_status: dict[str, int] = {}
    for r in groups:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1

    promising = [r for r in groups if r["status"] in ("ready_for_shadow", "frozen_candidate", "promising_research")]
    ready = [r for r in groups if r["status"] == "ready_for_shadow"]
    frozen = [r for r in groups if r["status"] == "frozen_candidate"]

    best = next(iter(promising), None)
    confidence = "low"
    if best:
        if (best["final_opportunity_score"] or 0) > 0.30 and (best["robustness_score"] or 0) > 0.5:
            confidence = "medium"
        if (best["final_opportunity_score"] or 0) > 0.45 and (best["robustness_score"] or 0) > 0.65 \
                and best["status"] in ("ready_for_shadow", "frozen_candidate"):
            confidence = "high"

    # Sections
    parts = []
    parts.append(f"<h1>Odds Movement Edge Discovery — Discovery Report</h1>")
    parts.append(
        f"<p class='subtle'>Generated {_h(datetime.utcnow().isoformat(timespec='seconds'))} UTC. "
        f"Pipeline meta: <code>{_h(json.dumps(pipeline_meta or {}, default=str))}</code></p>"
    )

    parts.append("<div class='warn'>This is a discovery report, not betting advice. Results may be artefacts of finite samples or planted synthetic structure. Validate in shadow live before sizing capital.</div>")

    parts.append("<h2>1. Executive summary</h2>")
    parts.append("<div class='kvs'>")
    for k, v in [
        ("Markets analysed (groups)", n_total),
        ("Markets rejected", sum(c for s, c in by_status.items() if s.startswith("rejected_"))),
        ("Promising (research)", by_status.get("promising_research", 0)),
        ("Ready for shadow", by_status.get("ready_for_shadow", 0)),
        ("Frozen candidates", by_status.get("frozen_candidate", 0)),
        ("Best candidate", best and f"{best['sport']}/{best['market_family']}/{best['country']}/{best['league']}"),
        ("Confidence", confidence),
    ]:
        parts.append(f"<div>{_h(k)}</div><div>{_h(v)}</div>")
    parts.append("</div>")

    if not promising:
        parts.append("<div class='bad'>No group cleared the rejection thresholds. <strong>No evidence of edge.</strong> Recommendation: collect more / better data, or accept that the markets scanned here are too efficient.</div>")
    elif confidence == "low":
        parts.append("<div class='warn'>Top candidates look like <strong>weak anomalies or likely overfit</strong>. Treat as research signals only.</div>")
    elif confidence == "medium":
        parts.append("<div class='warn'>Top candidates look <strong>promising but need shadow live</strong> validation before committing capital.</div>")
    else:
        parts.append("<div class='ok'>One or more candidates look like <strong>strong forward-test candidates</strong>. Recommend freezing and shadow live.</div>")

    parts.append("<h2>2. Ranking — all groups</h2>")
    headers = [
        "sport", "country", "league", "market_family", "market_type",
        "line_bucket", "period", "book_grp", "n_events",
        "data_trust", "eff_score", "clv (test)", "roi (test)",
        "robustness", "overfit_risk", "final_score", "status",
    ]
    rows = [
        [
            r["sport"], r["country"], r["league"], r["market_family"], r["market_type"],
            r["line_bucket"], r["period"], r["bookmaker_group"], r["sample_size"],
            _fmt(r["data_quality_score"], 3),
            _fmt(r["efficiency_score"], 3),
            _fmt(r["clv_score"], 4),
            _fmt(r["roi_score"], 4),
            _fmt(r["robustness_score"], 3),
            _fmt(r["overfit_risk_score"], 3),
            _fmt(r["final_opportunity_score"], 3),
            r["status"],
        ]
        for r in groups
    ]
    parts.append(_table(headers, rows))

    parts.append("<h2>3. Efficiency map</h2>")
    eff_rows = [
        [r["sport"], r["market_family"], r["market_type"], r["line_bucket"], r["period"],
         _fmt(r["efficiency_score"], 3), _fmt(r["robustness_score"], 3), r["status"]]
        for r in groups
    ]
    parts.append(_table(
        ["sport", "market_family", "market_type", "line_bucket", "period", "eff_score", "robustness", "status"],
        eff_rows,
    ))

    parts.append("<h2>4. Edge diagnostic — CLV vs ROI per group</h2>")
    diag_rows = [
        [r["sport"], r["market_family"], r["market_type"],
         _fmt(r["clv_score"], 4), _fmt(r["roi_score"], 4),
         _fmt((r["clv_score"] or 0) - (r["roi_score"] or 0), 4),
         r["status"]]
        for r in groups
    ]
    parts.append(_table(
        ["sport", "market_family", "market_type", "test_clv", "test_roi", "clv-roi gap", "status"],
        diag_rows,
    ))

    parts.append("<h2>5. Overfit diagnostic</h2>")
    hyp_rows = conn.execute(
        """
        SELECT dg.sport, dg.market_family, dg.market_type, dg.line_bucket,
               h.family, h.rule_json, h.train_clv, h.test_clv, h.train_roi, h.test_roi,
               h.bets_train, h.bets_test, h.bootstrap_p, h.permutation_p, h.final_status
        FROM hypotheses h
        JOIN discovery_groups dg USING (discovery_group_id)
        ORDER BY h.test_clv DESC NULLS LAST
        LIMIT 100
        """
    ).fetchall()
    parts.append(_table(
        ["sport", "market_family", "market_type", "line_bucket", "family", "rule",
         "train_clv", "test_clv", "train_roi", "test_roi",
         "n_train", "n_test", "boot_p", "perm_p", "status"],
        [[
            r["sport"], r["market_family"], r["market_type"], r["line_bucket"],
            r["family"], r["rule_json"],
            _fmt(r["train_clv"], 4), _fmt(r["test_clv"], 4),
            _fmt(r["train_roi"], 4), _fmt(r["test_roi"], 4),
            r["bets_train"], r["bets_test"],
            _fmt(r["bootstrap_p"], 3), _fmt(r["permutation_p"], 3),
            r["final_status"],
        ] for r in hyp_rows],
    ))

    parts.append("<h2>6. Mapping summary</h2>")
    if mapping_summary:
        parts.append(f"<pre>{_h(json.dumps(mapping_summary, indent=2, default=str))}</pre>")
    else:
        parts.append("<p class='subtle'>No mapping summary captured.</p>")

    parts.append("<h2>7. Recommendation</h2>")
    if not promising:
        parts.append("<p>Do not proceed. Collect more / better data first.</p>")
    elif ready or frozen:
        parts.append("<p>Run the top-ranked candidates in shadow live before sizing capital. Re-run discovery after collecting fresh data; check if the same groups continue to rank.</p>")
    else:
        parts.append("<p>Treat top-ranked groups as <strong>research</strong> hypotheses only. The evidence here is consistent with chance after multiple-testing correction.</p>")

    html_doc = (
        f"<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>Discovery Report</title><style>{CSS}</style></head>"
        f"<body>{''.join(parts)}</body></html>"
    )
    output_path.write_text(html_doc, encoding="utf-8")
    return output_path
