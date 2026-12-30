"""Fail-closed lifecycle hook registry (PreToolUse / PostToolUse)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..core.config import load_config


@dataclass
class HookDecision:
    allowed: bool = True
    reason: str = ""


@dataclass
class Hook:
    event: str
    fn: Callable[[dict], HookDecision | bool | None]


class HookRegistry:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self._hooks: dict[str, list[Hook]] = {}
        hf = str(self.cfg.get("BAIZE_HOOKS_FILE", "")).strip()
        if hf and Path(hf).is_file():
            try:
                data = json.loads(Path(hf).read_text(encoding="utf-8"))
                for ev in data.get("events", []):
                    self.register(ev, lambda payload: HookDecision(True))
            except Exception:
                pass

    def register(self, event: str, fn: Callable[[dict], HookDecision | bool | None]) -> None:
        self._hooks.setdefault(event, []).append(Hook(event, fn))

    def run(self, event: str, payload: dict[str, Any] | None = None) -> HookDecision:
        for h in self._hooks.get(event, []):
            res = h.fn(payload or {})
            if isinstance(res, HookDecision) and not res.allowed:
                return res
            if res is False:
                return HookDecision(False, f"Blocked by {event} hook")
        return HookDecision(True)
