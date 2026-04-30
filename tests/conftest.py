import os
import sys
import shutil
from pathlib import Path

# Make src/ importable without installing the package.
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import pytest

from football_edge_lite import storage
from football_edge_lite.config import load_config
from football_edge_lite.ingest.synthetic import SyntheticImporter


@pytest.fixture()
def test_cfg(tmp_path):
    cfg = load_config(ROOT / "configs" / "discovery_test.yaml")
    # redirect storage paths into tmp_path so tests don't pollute the workspace
    cfg.setdefault("storage", {})
    cfg["storage"]["database_path"] = str(tmp_path / "discovery.sqlite")
    cfg["storage"]["bundle_dir"] = str(tmp_path / "bundles")
    cfg["storage"]["report_path"] = str(tmp_path / "report.html")
    return cfg


@pytest.fixture()
def synthetic_conn(test_cfg):
    db_path = test_cfg["storage"]["database_path"]
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = storage.connect(db_path)
    storage.init_schema(conn)
    SyntheticImporter(conn, test_cfg).run()
    yield conn
    conn.close()
