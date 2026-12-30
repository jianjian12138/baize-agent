"""Lightweight triple-store knowledge graph (JSONL-backed)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..core.config import load_config


def _graph_file(cfg: dict | None = None) -> Path:
    return Path((cfg or load_config())["BAIZE_PERSISTENCE_DIR"]) / "graph.jsonl"


def add(subject: str, predicate: str, obj: str, cfg: dict | None = None) -> dict[str, str]:
    p = _graph_file(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    rec = {"s": subject, "p": predicate, "o": obj, "ts": time.time()}
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def query(subject: str | None = None, predicate: str | None = None, obj: str | None = None,
          cfg: dict | None = None) -> list[dict[str, Any]]:
    p = _graph_file(cfg)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (subject is None or r.get("s") == subject) and (predicate is None or r.get("p") == predicate) and (obj is None or r.get("o") == obj):
            out.append(r)
    return out


def neighbors(node: str, cfg: dict | None = None) -> list[dict[str, Any]]:
    return query(subject=node, cfg=cfg) + query(obj=node, cfg=cfg)


def stats(cfg: dict | None = None) -> dict[str, int]:
    triples = query(cfg=cfg)
    nodes = {r["s"] for r in triples} | {r["o"] for r in triples}
    return {"triples": len(triples), "nodes": len(nodes)}
