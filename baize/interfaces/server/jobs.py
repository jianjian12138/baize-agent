"""SQLite WAL persistent async job queue & sliding-window rate limiter (zero-leak)."""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from ...core.config import load_config
from ...core.runtime_ctx import open_sqlite


class SlidingWindowRateLimiter:
    def __init__(self, rpm: int = 0) -> None:
        self.rpm = rpm
        self._lock = threading.Lock()
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        if self.rpm <= 0:
            return True
        now = time.monotonic()
        with self._lock:
            ts = [t for t in self._hits.get(key, []) if now - t < 60.0]
            if len(ts) >= self.rpm:
                self._hits[key] = ts
                return False
            ts.append(now)
            self._hits[key] = ts
            return True


class JobStore:
    def __init__(self, db_path: str | Path | None = None, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.db_path = Path(db_path) if db_path else Path(self.cfg["BAIZE_PERSISTENCE_DIR"]) / "jobs.sqlite3"
        with open_sqlite(self.db_path) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, kind TEXT, payload TEXT, "
                "status TEXT, result TEXT, error TEXT, created_at REAL, updated_at REAL)"
            )
            conn.execute("UPDATE jobs SET status='queued' WHERE status='running'")  # crash recovery

    def enqueue(self, kind: str, payload: dict[str, Any]) -> str:
        jid = uuid.uuid4().hex[:12]
        now = time.time()
        with open_sqlite(self.db_path) as conn:
            conn.execute("INSERT INTO jobs VALUES (?, ?, ?, 'queued', '', '', ?, ?)",
                         (jid, kind, json.dumps(payload), now, now))
        return jid

    def get(self, jid: str) -> dict[str, Any] | None:
        with open_sqlite(self.db_path) as conn:
            row = conn.execute("SELECT id, kind, payload, status, result, error, created_at, updated_at FROM jobs WHERE id=?", (jid,)).fetchone()
        if not row:
            return None
        return {"id": row[0], "kind": row[1], "payload": json.loads(row[2]), "status": row[3],
                "result": json.loads(row[4]) if row[4] else None, "error": row[5],
                "created_at": row[6], "updated_at": row[7]}

    def update(self, jid: str, status: str, result: Any = None, error: str = "") -> None:
        with open_sqlite(self.db_path) as conn:
            conn.execute("UPDATE jobs SET status=?, result=?, error=?, updated_at=? WHERE id=?",
                         (status, json.dumps(result) if result is not None else "", error, time.time(), jid))

    def cancel(self, jid: str) -> bool:
        with open_sqlite(self.db_path) as conn:
            cur = conn.execute("UPDATE jobs SET status='cancelled', updated_at=? WHERE id=? AND status IN ('queued','running')",
                               (time.time(), jid))
            return cur.rowcount > 0

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        with open_sqlite(self.db_path) as conn:
            rows = conn.execute("SELECT id, kind, status, created_at, updated_at FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [{"id": r[0], "kind": r[1], "status": r[2], "created_at": r[3], "updated_at": r[4]} for r in rows]
