"""Base ingest interface. Importers populate the storage tables and are
assumed to be idempotent (use UPSERTs)."""

from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from typing import Any, Mapping


class BaseImporter(ABC):
    name: str = "base"

    def __init__(self, conn: sqlite3.Connection, config: Mapping[str, Any]):
        self.conn = conn
        self.config = config

    @abstractmethod
    def run(self) -> dict[str, int]:
        """Execute ingestion. Return a small report dict (counts per table)."""
        raise NotImplementedError
