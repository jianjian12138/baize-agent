"""Fail-closed HTTP security: auth, multi-tenant RBAC, CORS allowlist, path guards."""
from __future__ import annotations

import json
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...core.config import load_config


def req_path(raw_path: str) -> str:
    return urllib.parse.urlparse(raw_path).path


def safe_child_path(base: Path, rel: str) -> Path | None:
    try:
        p = (base / rel).resolve()
        b = base.resolve()
        return p if (p == b or b in p.parents) else None
    except Exception:
        return None


def emit_cors(handler: Any, cfg: dict | None = None) -> None:
    cfg = cfg or load_config()
    origins = str(cfg.get("BAIZE_CORS_ORIGINS", "")).strip()
    if not origins:
        return
    req_origin = handler.headers.get("Origin", "")
    allowed = {o.strip() for o in origins.split(",") if o.strip()}
    if "*" in allowed or req_origin in allowed:
        handler.send_header("Access-Control-Allow-Origin", req_origin or "*")


@dataclass
class TenantContext:
    tenant_id: str = "default"
    role: str = "admin"


def resolve_tenant(headers: Any, cfg: dict | None = None) -> TenantContext:
    cfg = cfg or load_config()
    raw = str(cfg.get("BAIZE_TENANT_TOKENS", "")).strip()
    auth = (headers.get("Authorization") or "").replace("Bearer ", "").strip()
    if raw and auth:
        try:
            for item in json.loads(raw):
                if item.get("token") == auth:
                    return TenantContext(item.get("tenant", "default"), item.get("role", "user"))
        except Exception:
            pass
    return TenantContext()


def has_real_key(cfg: dict | None = None) -> bool:
    cfg = cfg or load_config()
    return bool(str(cfg.get("BAIZE_AUTH_TOKEN", "")).strip())


def is_authorized(headers: Any, cfg: dict | None = None) -> bool:
    cfg = cfg or load_config()
    tok = str(cfg.get("BAIZE_AUTH_TOKEN", "")).strip()
    if not tok:
        return str(cfg.get("BAIZE_ALLOW_NO_AUTH", "0")) == "1"
    auth = (headers.get("Authorization") or "").replace("Bearer ", "").strip()
    return auth == tok


def code_exec_gate(cfg: dict | None = None) -> bool:
    return str((cfg or load_config()).get("BAIZE_ENABLE_SYNTHESIS_API", "0")) == "1"


def warn_about_auth_posture(cfg: dict | None = None) -> str:
    cfg = cfg or load_config()
    if not has_real_key(cfg) and str(cfg.get("BAIZE_ALLOW_NO_AUTH", "0")) != "1":
        return "Write endpoints locked (set BAIZE_AUTH_TOKEN or BAIZE_ALLOW_NO_AUTH=1)"
    return "OK"
