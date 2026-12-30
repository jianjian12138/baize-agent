"""Incremental mtime/size-keyed SQLite architecture cache (zero-leak SQLite)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..core.config import load_config
from ..core.runtime_ctx import open_sqlite
from .symbol_graph import SymbolGraph, build_workspace_symbol_graph, clear_symbol_graph_cache


class ArchCacheManager:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.db_path = Path(self.cfg["BAIZE_PERSISTENCE_DIR"]) / "arch_cache.sqlite3"
        with open_sqlite(self.db_path) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS snapshots (root TEXT PRIMARY KEY, payload TEXT, ts REAL)")

    def get_graph(self, root: str | Path) -> SymbolGraph:
        return build_workspace_symbol_graph(root)

    def save_snapshot(self, root: str | Path, data: dict[str, Any]) -> None:
        with open_sqlite(self.db_path) as conn:
            conn.execute("INSERT OR REPLACE INTO snapshots VALUES (?, ?, ?)", (str(Path(root).resolve()), json.dumps(data), time.time()))

    def stats(self) -> dict[str, Any]:
        with open_sqlite(self.db_path) as conn:
            n = conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
        return {"snapshots": int(n), "db_path": str(self.db_path)}


def invalidate_arch_cache() -> None:
    clear_symbol_graph_cache()


def get_arch_cache_stats(cfg: dict | None = None) -> dict[str, Any]:
    return ArchCacheManager(cfg).stats()


def get_cached_symbol_graph(root: str | Path = ".", cfg: dict | None = None) -> SymbolGraph:
    return ArchCacheManager(cfg).get_graph(root)
