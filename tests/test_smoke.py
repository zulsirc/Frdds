"""End-to-end smoke test of the run-discovery-pipeline command."""

from pathlib import Path

import pytest

from football_edge_lite import cli


def test_run_discovery_pipeline_smoke(tmp_path, monkeypatch):
    # Use the small test config
    cfg_path = Path(__file__).resolve().parents[1] / "configs" / "discovery_test.yaml"
    # Redirect storage by monkeypatching cwd into tmp_path so the pipeline
    # writes there.
    monkeypatch.chdir(tmp_path)

    # Copy config into tmp_path/configs
    target_cfg = tmp_path / "configs" / "discovery_test.yaml"
    target_cfg.parent.mkdir(parents=True, exist_ok=True)
    target_cfg.write_text(cfg_path.read_text(encoding="utf-8"), encoding="utf-8")

    rc = cli.main(["--config", str(target_cfg), "run-discovery-pipeline", "--fresh"])
    assert rc == 0
    report = tmp_path / "var" / "test_reports" / "discovery_report.html"
    assert report.exists(), "discovery_report.html should have been generated"
    text = report.read_text(encoding="utf-8")
    assert "Discovery Report" in text
    assert "Ranking" in text
