"""TF-IDF & native-accelerated vector search, RAG corpus builder, and skill outcome scoring."""
from __future__ import annotations

import ctypes, json, math, re
from collections import Counter
from pathlib import Path
from typing import Any

from .. import _native
from ..core.config import load_config

_TOK_RE = re.compile(r"[A-Za-z0-9_\u4e00-\u9fff]+")


def tokenize(text: str) -> list[str]:
    return _TOK_RE.findall((text or "").lower())


class TfidfIndex:
    def __init__(self) -> None:
        self.docs: dict[str, str] = {}
        self.tfs: dict[str, Counter] = {}
        self.idf: dict[str, float] = {}
        self.vecs: dict[str, dict[str, float]] = {}
        self.native_ids: list[str] = []
        self.native_mat: ctypes.Array | None = None

    def add(self, doc_id: str, text: str) -> None:
        self.docs[doc_id] = text

    def build(self) -> None:
        if not self.docs:
            return
        self.tfs.clear()
        self.vecs.clear()
        if _native.has_native() and len(self.docs) >= 64:
            self.native_ids = list(self.docs.keys())
            dim = 64
            flat: list[float] = []
            for did in self.native_ids:
                flat.extend(_native.hash_embed(self.docs[did], dim))
            self.native_mat = (ctypes.c_float * (len(self.native_ids) * dim))(*flat)
            return
        n = len(self.docs)
        df: Counter = Counter()
        for did, text in self.docs.items():
            tf = Counter(tokenize(text))
            self.tfs[did] = tf
            for t in tf:
                df[t] += 1
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}
        for did, tf in self.tfs.items():
            v = {t: (1.0 + math.log(c)) * self.idf.get(t, 1.0) for t, c in tf.items()}
            norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
            self.vecs[did] = {t: x / norm for t, x in v.items()}

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        if not self.vecs and self.native_mat is None:
            self.build()
        if self.native_mat is not None:
            qv = _native.hash_embed(query, 64)
            hits = _native.batch_top_k(qv, self.native_mat, len(self.native_ids), 64, top_k)
            return [{"id": self.native_ids[i], "score": round(s, 4), "text": self.docs[self.native_ids[i]][:200]} for i, s in hits]
        q_toks = tokenize(query)
        if not q_toks:
            return []
        q_tf = Counter(q_toks)
        qv = {t: (1.0 + math.log(c)) * self.idf.get(t, 1.0) for t, c in q_tf.items()}
        qn = math.sqrt(sum(x * x for x in qv.values())) or 1.0
        qv = {t: x / qn for t, x in qv.items()}
        scored = []
        for did, dv in self.vecs.items():
            s = sum(qv[t] * dv[t] for t in qv if t in dv)
            if s > 0:
                scored.append({"id": did, "score": round(s, 4), "text": self.docs[did][:200]})
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:top_k]


class EmbeddingBackend:
    def embed(self, text: str) -> list[float]:
        return _native.hash_embed(text, 128)


def get_backend(cfg: dict | None = None) -> EmbeddingBackend:
    return EmbeddingBackend()


def build_corpus(cfg: dict | None = None) -> list[dict[str, str]]:
    cfg = cfg or load_config()
    corpus: list[dict[str, str]] = []
    assets = Path(cfg["BAIZE_ASSETS_DIR"]) / "skills"
    if assets.is_dir():
        for p in sorted(assets.rglob("SKILL.md"))[:200]:
            corpus.append({"id": str(p.relative_to(assets)), "text": p.read_text(encoding="utf-8", errors="replace")[:2000]})
    return corpus


def expand_query(query: str) -> str:
    return query.strip()


def retrieve(query: str, cfg: dict | None = None, corpus: list[dict] | None = None, top_k: int = 5) -> list[dict]:
    docs = corpus if corpus is not None else build_corpus(cfg)
    idx = TfidfIndex()
    for d in docs:
        idx.add(d["id"], d["text"])
    idx.build()
    return idx.search(expand_query(query), top_k=top_k)


def augment(query: str, cfg: dict | None = None, top_k: int = 3) -> str:
    hits = retrieve(query, cfg=cfg, top_k=top_k)
    return "\n".join(f"[{h['id']}] {h['text']}" for h in hits)


def record_skill_outcome(skill: str, success: bool, cfg: dict | None = None) -> None:
    cfg = cfg or load_config()
    p = Path(cfg["BAIZE_PERSISTENCE_DIR"]) / "skill_scores.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    rec = data.setdefault(skill, {"ok": 0, "fail": 0})
    rec["ok" if success else "fail"] += 1
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")


def skill_scores(cfg: dict | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    p = Path(cfg["BAIZE_PERSISTENCE_DIR"]) / "skill_scores.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
