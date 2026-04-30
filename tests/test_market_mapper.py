from football_edge_lite.discovery import market_mapper


def test_market_mapper_creates_groups(synthetic_conn):
    summary = market_mapper.map_markets(synthetic_conn)
    assert summary["n_groups"] > 0
    sports = {row["sport"] for row in summary["events_per_sport"]}
    # The test config covers football and basketball
    assert "football" in sports
    assert "basketball" in sports
    n_groups = synthetic_conn.execute(
        "SELECT COUNT(*) AS n FROM discovery_groups"
    ).fetchone()["n"]
    assert n_groups == summary["n_groups"]


def test_market_mapper_groups_per_market_family(synthetic_conn):
    market_mapper.map_markets(synthetic_conn)
    rows = synthetic_conn.execute(
        "SELECT DISTINCT sport, market_family FROM discovery_groups"
    ).fetchall()
    families = {(r["sport"], r["market_family"]) for r in rows}
    # The test config has at least these (sport, family) combos
    assert ("football", "moneyline") in families
    assert ("football", "totals") in families
    assert ("football", "corners") in families
    assert ("basketball", "moneyline") in families
    assert ("basketball", "player_prop") in families
