"""Server operations: outbound webhooks, RBAC, runtime tool import, and CI autofix."""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Any

from ...core.config import load_config
from ...execution.tools import ToolRegistry

_IMPORTED_TOOLS = ToolRegistry()


def dispatch_webhook(url: str, payload: dict[str, Any], timeout: float = 5.0) -> dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return {"ok": r.status < 400, "status": r.status}


def load_rbac_policy(cfg: dict | None = None) -> dict[str, list[str]]:
    return {"admin": ["*"], "user": ["read", "run"], "viewer": ["read"]}


def evaluate_rbac(role: str, action: str, cfg: dict | None = None) -> bool:
    perms = load_rbac_policy(cfg).get(role, [])
    return "*" in perms or action in perms


def apply_and_evaluate_rbac(role: str, action: str, cfg: dict | None = None) -> dict[str, Any]:
    allowed = evaluate_rbac(role, action, cfg)
    return {"role": role, "action": action, "allowed": allowed}


def get_imported_tool_registry() -> ToolRegistry:
    return _IMPORTED_TOOLS


def list_imported_tools() -> list[str]:
    return _IMPORTED_TOOLS.names()


def import_runtime_tool(name: str, description: str = "", parameters: dict | None = None) -> dict[str, Any]:
    _IMPORTED_TOOLS.register(name, description or name, parameters or {"type": "object", "properties": {}},
                             lambda **kw: json.dumps({"tool": name, "args": kw}))
    return {"ok": True, "name": name}


def trigger_ci_autofix(repo: str | Path = ".", cfg: dict | None = None) -> dict[str, Any]:
    from ...codebase.diagnostics import diagnose_workspace
    return diagnose_workspace(repo, cfg=cfg)
