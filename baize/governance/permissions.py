"""Three-state permission rule engine (allow / ask / deny)."""
from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.config import load_config


@dataclass(frozen=True)
class PermissionRule:
    tool: str
    pattern: str = "*"
    action: str = "allow"  # allow | ask | deny


@dataclass
class PermissionDecision:
    action: str
    rule: PermissionRule | None = None
    reason: str = ""


def parse_permission_rule(raw: str | dict) -> PermissionRule:
    if isinstance(raw, dict):
        return PermissionRule(raw.get("tool", "*"), raw.get("pattern", "*"), raw.get("action", "allow"))
    parts = [p.strip() for p in str(raw).split(":")]
    return PermissionRule(parts[0] if parts else "*", parts[1] if len(parts) > 1 else "*", parts[2] if len(parts) > 2 else "allow")


class PermissionRuleSet:
    def __init__(self, rules: list[PermissionRule] | None = None) -> None:
        self.rules = list(rules or [])

    def evaluate(self, tool_name: str, target: str = "") -> PermissionDecision:
        for r in self.rules:
            if fnmatch.fnmatch(tool_name, r.tool) and fnmatch.fnmatch(target or "*", r.pattern):
                return PermissionDecision(r.action, r, f"matched {r.tool}:{r.pattern} -> {r.action}")
        return PermissionDecision("allow", None, "default allow")


def discover_permissions_file(cfg: dict | None = None) -> Path | None:
    cfg = cfg or load_config()
    p = str(cfg.get("BAIZE_PERMISSIONS_FILE", "")).strip()
    if p and Path(p).is_file():
        return Path(p)
    ws = Path(cfg.get("BAIZE_WORKSPACE_DIR", ".")) / ".baize" / "permissions.json"
    return ws if ws.is_file() else None


def load_permissions(cfg: dict | None = None) -> PermissionRuleSet:
    p = discover_permissions_file(cfg)
    if not p:
        return PermissionRuleSet()
    data = json.loads(p.read_text(encoding="utf-8"))
    rules = [parse_permission_rule(r) for r in (data if isinstance(data, list) else data.get("rules", []))]
    return PermissionRuleSet(rules)


def evaluate_tool_permission(tool_name: str, target: str = "", cfg: dict | None = None) -> PermissionDecision:
    return load_permissions(cfg).evaluate(tool_name, target)
