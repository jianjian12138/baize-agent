"""SQLite FTS5 + Embedding + RRF hybrid semantic search index (zero-leak SQLite)."""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .. import _native
from ..core.config import load_config
from ..core.runtime_ctx import open_sqlite


@dataclass
class SearchHit:
    doc_id: str
    source: str
    title: str
    snippet: str
    score: float
    fts_rank: int | None = None
    vec_rank: int | None = None
    mode: str = "hybrid"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _safe_fts_query(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]+", query or "")
    return " OR ".join(f'"{t}"' for t in tokens[:16])


class HybridSearchIndex:
    def __init__(self, db_path: str | Path | dict[str, Any] | None = None, cfg: dict[str, Any] | None = None) -> None:
        if isinstance(db_path, dict) and cfg is None:
            cfg, db_path = db_path, None
        self.cfg = cfg or load_config()
        if db_path is None:
            custom = str(self.cfg.get("BAIZE_HYBRID_INDEX_PATH") or "").strip()
            db_path = Path(custom) if custom else Path(self.cfg["BAIZE_PERSISTENCE_DIR"]) / "hybrid_index.sqlite3"
        self.db_path = Path(db_path)
        with open_sqlite(self.db_path) as conn:
            conn.executescript(
                "CREATE TABLE IF NOT EXISTS docs (doc_id TEXT PRIMARY KEY, source TEXT, title TEXT, "
                "content TEXT, sha256 TEXT, mtime REAL, embedding_json TEXT DEFAULT '');"
                "CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(doc_id UNINDEXED, source UNINDEXED, title, content);"
            )

    def index_document(self, doc_id: str, title: str, content: str, source: str = "code",
                       embedding: list[float] | None = None) -> bool:
        sha = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()
        emb = embedding if embedding is not None else _native.hash_embed(f"{title}\n{content[:2000]}", 64)
        with open_sqlite(self.db_path) as conn:
            row = conn.execute("SELECT sha256 FROM docs WHERE doc_id=?", (doc_id,)).fetchone()
            if row and row[0] == sha:
                return False
            conn.execute(
                "INSERT OR REPLACE INTO docs (doc_id, source, title, content, sha256, mtime, embedding_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (doc_id, source, title, content, sha, time.time(), json.dumps(emb)),
            )
            conn.execute("DELETE FROM docs_fts WHERE doc_id=?", (doc_id,))
            conn.execute("INSERT INTO docs_fts (doc_id, source, title, content) VALUES (?, ?, ?, ?)",
                         (doc_id, source, title, content))
        return True

    def search(self, query: str, top_k: int = 8, source: str | None = None) -> list[SearchHit]:
        fts_q = _safe_fts_query(query)
        q_emb = _native.hash_embed(query, 64)
        fts_ranks: dict[str, int] = {}
        vec_scores: list[tuple[str, float]] = []
        meta: dict[str, tuple[str, str, str]] = {}

        with open_sqlite(self.db_path) as conn:
            if fts_q:
                sql = "SELECT doc_id, source, title, content FROM docs_fts WHERE docs_fts MATCH ?"
                params: list[Any] = [fts_q]
                if source:
                    sql += " AND source=?"
                    params.append(source)
                sql += " LIMIT ?"
                params.append(top_k * 3)
                for rank, (did, src, ttl, cnt) in enumerate(conn.execute(sql, params), 1):
                    fts_ranks[did] = rank
                    meta[did] = (src, ttl, cnt)
            sql2 = "SELECT doc_id, source, title, content, embedding_json FROM docs" + (" WHERE source=?" if source else "")
            for did, src, ttl, cnt, ej in conn.execute(sql2, (source,) if source else ()):
                meta.setdefault(did, (src, ttl, cnt))
                if ej:
                    try:
                        s = _native.cosine_f32(q_emb, json.loads(ej))
                        if s > 0:
                            vec_scores.append((did, s))
                    except Exception:
                        pass

        vec_scores.sort(key=lambda x: x[1], reverse=True)
        vec_ranks = {did: r for r, (did, _) in enumerate(vec_scores[: top_k * 3], 1)}
        k = 60.0
        hits: list[SearchHit] = []
        for did in set(fts_ranks) | set(vec_ranks):
            fr, vr = fts_ranks.get(did), vec_ranks.get(did)
            rrf = (1.0 / (k + fr) if fr else 0.0) + (1.0 / (k + vr) if vr else 0.0)
            src, ttl, cnt = meta[did]
            hits.append(SearchHit(did, src, ttl, cnt[:240], round(rrf, 6), fr, vr))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]

    def stats(self) -> dict[str, Any]:
        with open_sqlite(self.db_path) as conn:
            total = conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        return {"total_docs": int(total), "db_path": str(self.db_path)}
