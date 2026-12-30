"""Episodic/semantic memory, bounded profile store, log distillation, and SQLite WAL TeamMemory."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..core.config import load_config
from ..core.runtime_ctx import open_sqlite


def _pdir(cfg: dict | None = None) -> Path:
    return Path((cfg or load_config())["BAIZE_PERSISTENCE_DIR"])


def log_event(text: str, tags: list[str] | None = None, cfg: dict | None = None) -> Path:
    d = _pdir(cfg) / "logs"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{time.strftime('%Y-%m-%d')}.jsonl"
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "text": text, "tags": tags or []}
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return f


def remember(text: str, cfg: dict | None = None) -> Path:
    p = _pdir(cfg) / "notes.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(f"- [{time.strftime('%Y-%m-%d %H:%M')}] {text}\n")
    return p


def recall(query: str, cfg: dict | None = None, limit: int = 20) -> list[dict[str, Any]]:
    q = (query or "").lower()
    hits: list[dict[str, Any]] = []
    pdir = _pdir(cfg)
    notes = pdir / "notes.md"
    if notes.exists():
        for line in notes.read_text(encoding="utf-8", errors="replace").splitlines():
            if not q or q in line.lower():
                hits.append({"source": "notes", "text": line})
    logs = pdir / "logs"
    if logs.is_dir():
        for f in sorted(logs.glob("*.jsonl"), reverse=True):
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if not q or q in line.lower():
                    try:
                        hits.append({"source": f.name, **json.loads(line)})
                    except Exception:
                        hits.append({"source": f.name, "text": line})
                if len(hits) >= limit:
                    return hits[:limit]
    return hits[:limit]


def compress(days: int = 30, cfg: dict | None = None) -> dict[str, int]:
    pdir = _pdir(cfg)
    logs = pdir / "logs"
    cutoff = time.strftime("%Y-%m-%d", time.gmtime(time.time() - days * 86400))
    files = events = 0
    if logs.is_dir():
        for f in sorted(logs.glob("*.jsonl")):
            if f.stem <= cutoff:
                lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
                for ln in lines:
                    try:
                        remember(json.loads(ln).get("text", ln), cfg=cfg)
                        events += 1
                    except Exception:
                        pass
                f.unlink(missing_ok=True)
                files += 1
    return {"compressed_files": files, "events_distilled": events}


def archive_old_logs(days: int = 30, cfg: dict | None = None) -> dict[str, int]:
    return compress(days=days, cfg=cfg)


def stats(cfg: dict | None = None) -> dict[str, Any]:
    pdir = _pdir(cfg)
    logs = list((pdir / "logs").glob("*.jsonl")) if (pdir / "logs").is_dir() else []
    notes = (pdir / "notes.md").read_text(encoding="utf-8", errors="replace").splitlines() if (pdir / "notes.md").exists() else []
    return {"log_files": len(logs), "notes_lines": len(notes)}


class TeamMemory:
    def __init__(self, db_path: str | Path | None = None, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.db_path = Path(db_path) if db_path else _pdir(self.cfg) / "team_memory.sqlite3"
        with open_sqlite(self.db_path) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, val TEXT, author TEXT, ts REAL)")

    def put(self, key: str, value: Any, author: str = "agent") -> None:
        with open_sqlite(self.db_path) as conn:
            conn.execute("INSERT OR REPLACE INTO kv VALUES (?, ?, ?, ?)", (key, json.dumps(value), author, time.time()))

    def get(self, key: str, default: Any = None) -> Any:
        with open_sqlite(self.db_path) as conn:
            row = conn.execute("SELECT val FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def list_all(self) -> dict[str, Any]:
        with open_sqlite(self.db_path) as conn:
            rows = conn.execute("SELECT key, val FROM kv").fetchall()
        return {k: json.loads(v) for k, v in rows}


class BoundedMemoryStore:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.max_chars = int(self.cfg.get("BAIZE_MEMORY_MAX_CHARS", 2400))
        self.path = _pdir(self.cfg) / "MEMORY.md"

    def read(self) -> str:
        return self.path.read_text(encoding="utf-8", errors="replace")[: self.max_chars] if self.path.exists() else ""

    def append(self, entry: str) -> str:
        cur = self.read()
        nxt = (cur + "\n- " + entry.strip()).strip()
        if len(nxt) > self.max_chars:
            nxt = nxt[-self.max_chars:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(nxt + "\n", encoding="utf-8")
        return nxt
