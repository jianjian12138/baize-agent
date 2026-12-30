"""Pre-flight prior-art & skill library reconnaissance."""
from __future__ import annotations

import re
from typing import Any
from ..knowledge import skills as sk


def extract_keywords(goal: str) -> list[str]:
    return [w for w in re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]+", (goal or "").lower()) if len(w) >= 2][:12]


def recon_library(goal: str, cfg: dict | None = None) -> list[dict[str, str]]:
    hits: dict[str, dict] = {}
    for kw in extract_keywords(goal):
        for s in sk.search(kw, cfg=cfg):
            hits[s["name"]] = s
    return list(hits.values())


def recon(goal: str, cfg: dict | None = None) -> dict[str, Any]:
    kws = extract_keywords(goal)
    matches = recon_library(goal, cfg=cfg)
    return {"keywords": kws, "local_matches": matches, "count": len(matches)}
