"""Skill draft verifier and deterministic skill runner."""
from __future__ import annotations

from typing import Any
from ..core.config import load_config
from .skills import get_skill_content, record_usage, verify_skill_draft


class SkillRunner:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()

    def run(self, name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        content = get_skill_content(name, self.cfg)
        if not content:
            return {"ok": False, "error": f"Skill {name!r} not found"}
        record_usage(name, self.cfg)
        return {"ok": True, "skill": name, "content_len": len(content), "params": params or {}}
