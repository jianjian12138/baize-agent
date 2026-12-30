"""HTTP GET route dispatcher."""
from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any

from ... import __version__
from ...codebase.diagnostics import diagnose_workspace
from ...codebase.impact import analyze_blast_radius
from ...core.config import load_config
from ...core.cost_ledger import get_cost_ledger
from ...core.sessions import build_session_tree
from ...execution.checkpoint import GitCheckpointManager
from ...execution.sandbox import sandbox_posture
from ...governance.dlp import AuditLedger
from ...governance.eval_harness import EvalHistoryStore
from ...governance.observability import obs
from ...governance.telemetry import get_tracer
from ...knowledge import memory as mem, skills as sk
from ...knowledge.hybrid_index import HybridSearchIndex
from ...orchestration.spec_workflow import get_spec_manager
from ..approval import get_approval_queue
from ..desktop import read_studio_asset, render_desktop_studio
from .operations import list_imported_tools
from .security import safe_child_path


def handle_export_session(session_id: str, cfg: dict) -> tuple[int, str, bytes]:
    p = safe_child_path(Path(cfg["BAIZE_SESSIONS_DIR"]), f"{session_id}.jsonl")
    if not p or not p.is_file():
        return 404, "application/json", json.dumps({"error": "session not found"}).encode("utf-8")
    return 200, "application/x-ndjson", p.read_bytes()


def handle_git_status_or_diff(path: str, cfg: dict) -> tuple[int, dict]:
    from ...execution import proc as proc_mod
    ws = cfg.get("BAIZE_WORKSPACE_DIR", ".")
    args = ["git", "-C", str(ws), "diff" if "diff" in path else "status", "--short" if "status" in path else ""]
    res = proc_mod.run([a for a in args if a], timeout=10.0)
    return 200, {"ok": res.returncode == 0, "output": res.stdout}


def dispatch_get(path: str, query: str, cfg: dict, job_store: Any) -> tuple[int, str, bytes]:
    qs = urllib.parse.parse_qs(query)

    def _json(code: int, obj: Any) -> tuple[int, str, bytes]:
        return code, "application/json", json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")

    if path == "/health":
        return _json(200, {"status": "ok", "version": __version__, "execution_boundary": "local"})
    if path in ("/", "/studio", "/dashboard"):
        return 200, "text/html; charset=utf-8", render_desktop_studio().encode("utf-8")
    if path.startswith("/studio/"):
        asset = read_studio_asset(path.removeprefix("/studio/"))
        if asset is None:
            return _json(404, {"error": "asset not found"})
        ctype = "application/javascript" if path.endswith(".js") else ("text/css" if path.endswith(".css") else "text/html")
        return 200, ctype, asset
    if path == "/metrics":
        return 200, "text/plain; version=0.0.4", obs.prometheus_text().encode("utf-8")
    if path == "/api/status":
        return _json(200, {"version": __version__, "sandbox": sandbox_posture(cfg),
                           "yolo_mode": str(cfg.get("BAIZE_YOLO_MODE", "0")) == "1", "tools": list_imported_tools()})
    if path == "/api/jobs":
        return _json(200, {"jobs": job_store.list()})
    if path.startswith("/api/jobs/"):
        j = job_store.get(path.removeprefix("/api/jobs/"))
        return _json(200, j) if j else _json(404, {"error": "job not found"})
    if path == "/api/checkpoints":
        return _json(200, {"checkpoints": GitCheckpointManager(cfg=cfg).list()})
    if path == "/api/approvals":
        return _json(200, {"approvals": get_approval_queue(cfg).list()})
    if path == "/api/sessions":
        return _json(200, {"tree": build_session_tree(cfg)})
    if path.startswith("/api/sessions/") and path.endswith("/export"):
        sid = path.removeprefix("/api/sessions/").removesuffix("/export")
        return handle_export_session(sid, cfg)
    if path in ("/api/git/status", "/api/git/diff"):
        c, d = handle_git_status_or_diff(path, cfg)
        return _json(c, d)
    if path == "/api/skills":
        return _json(200, {"skills": sk.search(qs.get("q", [""])[0], cfg=cfg)})
    if path == "/api/memory":
        return _json(200, {"stats": mem.stats(cfg=cfg), "bounded": mem.BoundedMemoryStore(cfg).read()})
    if path == "/api/search":
        q = qs.get("q", [""])[0]
        return _json(200, {"hits": [h.to_dict() for h in HybridSearchIndex(cfg=cfg).search(q)]})
    if path == "/api/budget":
        return _json(200, get_cost_ledger(cfg).summary(qs.get("session_id", [None])[0]))
    if path == "/api/audit":
        ok, n = AuditLedger(cfg=cfg).verify_chain()
        return _json(200, {"valid": ok, "entries": n, "tail": AuditLedger(cfg=cfg).tail()})
    if path == "/api/traces":
        return _json(200, {"spans": get_tracer().recent()})
    if path == "/api/eval":
        return _json(200, {"runs": EvalHistoryStore(cfg=cfg).list()})
    if path == "/api/spec":
        return _json(200, get_spec_manager().status())
    if path == "/api/agents":
        from ...orchestration.swarm import AgentProfileRegistry
        return _json(200, {"agents": AgentProfileRegistry(cfg).list_profiles()})
    if path == "/api/diagnostics":
        return _json(200, diagnose_workspace(cfg.get("BAIZE_WORKSPACE_DIR", "."), cfg=cfg))
    if path == "/api/impact":
        t = qs.get("target", ["baize"])[0]
        return _json(200, analyze_blast_radius(t, root=cfg.get("BAIZE_WORKSPACE_DIR", ".")).to_dict())
    if path == "/api/config":
        return _json(200, {"autonomy_level": int(cfg.get("BAIZE_AUTONOMY_LEVEL", 2)),
                           "autonomy": cfg.get("BAIZE_AUTONOMY", "balanced"),
                           "plan_mode": str(cfg.get("BAIZE_PLAN_MODE", "0")) in ("1", "true")})
    if path == "/api/context/slice":
        from ...codebase.repo_map import slice_code_context
        fp = qs.get("path", [""])[0]
        ln = int(qs.get("line", ["1"])[0] or 1)
        return _json(200, {"ok": True, "path": fp, "slice": slice_code_context(fp, ln) if fp else ""})
    if path in ("/v1/legacy", "/api/v1/old"):
        return _json(410, {"error": "gone", "reason": "legacy endpoint retired"})
    return _json(404, {"error": f"Not found: {path}"})
