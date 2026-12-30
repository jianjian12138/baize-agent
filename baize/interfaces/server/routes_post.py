"""HTTP POST route dispatcher."""
from __future__ import annotations

import json
from typing import Any

from ...core.agent import Agent
from ...execution.checkpoint import GitCheckpointManager
from ...ext.channels import get_channel_gateway
from ...ext.mcp.dispatcher import MCPDispatcher
from ...knowledge import memory as mem
from ...knowledge.hybrid_index import HybridSearchIndex
from ...orchestration.orchestrator import Orchestrator
from ...orchestration.spec_workflow import get_spec_manager
from ..approval import get_approval_queue
from .operations import import_runtime_tool, trigger_ci_autofix


def dispatch_post(path: str, body: dict[str, Any], cfg: dict, job_store: Any) -> tuple[int, dict[str, Any]]:
    if path == "/run":
        goal = str(body.get("goal", "")).strip()
        if not goal:
            return 400, {"error": "goal is required"}
        from ...core.llm import LLMClient
        if not LLMClient(cfg=cfg).configured():
            return 503, {"error": "model not configured"}
        res = Agent(cfg=cfg).run(goal)
        return 200, {"ok": res.stopped_reason == "completed", "session_id": res.session_id,
                     "final_text": res.final_text, "steps": res.steps, "stopped_reason": res.stopped_reason}
    if path == "/api/config":
        if "autonomy_level" in body:
            lvl = int(body["autonomy_level"])
            if lvl not in (1, 2, 3):
                return 400, {"error": "autonomy_level must be 1, 2, or 3"}
            cfg["BAIZE_AUTONOMY_LEVEL"] = str(lvl)
            cfg["BAIZE_AUTONOMY"] = {1: "supervised", 2: "balanced", 3: "autonomous"}[lvl]
        return 200, {"ok": True, "autonomy_level": int(cfg.get("BAIZE_AUTONOMY_LEVEL", 2))}
    if path in ("/team", "/team/dag"):
        res = Orchestrator(cfg=cfg).orchestrate(body.get("goal", ""), verify_cmd=body.get("verify_cmd", ""))
        return 200, {"ok": res.ok, "run_id": res.run_id, "reports": [r.__dict__ for r in res.reports]}
    if path == "/api/jobs":
        jid = job_store.enqueue(body.get("kind", "run"), body)
        return 202, {"ok": True, "job_id": jid}
    if path.startswith("/api/jobs/") and path.endswith("/cancel"):
        jid = path.removeprefix("/api/jobs/").removesuffix("/cancel")
        return 200, {"ok": job_store.cancel(jid)}
    if path == "/api/checkpoints":
        cp = GitCheckpointManager(cfg=cfg).create(body.get("message", "api checkpoint"))
        return 200, {"ok": True, "checkpoint": cp.__dict__}
    if path == "/api/rollback":
        ok = GitCheckpointManager(cfg=cfg).rollback(body.get("checkpoint_id"))
        return 200, {"ok": ok}
    if path == "/api/approvals":
        aid = get_approval_queue(cfg).submit(body.get("tool", ""), body.get("args", {}))
        return 201, {"ok": True, "id": aid}
    if path.startswith("/api/approvals/") and path.endswith("/resolve"):
        aid = path.removeprefix("/api/approvals/").removesuffix("/resolve")
        ok = get_approval_queue(cfg).resolve(aid, bool(body.get("approved", False)))
        return (200 if ok else 404), {"ok": ok}
    if path == "/api/memory":
        mem.remember(body.get("text", ""), cfg=cfg)
        return 200, {"ok": True}
    if path == "/api/index":
        changed = HybridSearchIndex(cfg=cfg).index_document(
            body.get("doc_id", "doc"), body.get("title", ""), body.get("content", ""), body.get("source", "note"))
        return 200, {"ok": True, "indexed": changed}
    if path in ("/v1/legacy", "/api/v1/old"):
        return 410, {"error": "gone", "reason": "legacy endpoint retired"}
    if path == "/api/webhook/dispatch":
        url = str(body.get("url", "")).strip()
        if not url.startswith(("http://", "https://")):
            return 400, {"error": "invalid webhook url"}
        from .operations import dispatch_webhook
        return 200, dispatch_webhook(url, body.get("payload") or {})
    if path == "/api/security/rbac":
        role, action = str(body.get("role", "")).strip(), str(body.get("action", "")).strip()
        if not role or not action:
            return 400, {"error": "role and action are required"}
        from .operations import apply_and_evaluate_rbac
        return 200, apply_and_evaluate_rbac(role, action, cfg=cfg)
    if path == "/api/context/slice":
        from ...codebase.repo_map import slice_code_context
        fp = str(body.get("path", "")).strip()
        ln = int(body.get("line", 1) or 1)
        return 200, {"ok": True, "path": fp, "slice": slice_code_context(fp, ln) if fp else ""}
    if path == "/api/tools/import":
        name = str(body.get("name", "")).strip()
        if not name or not (body.get("source") or body.get("url") or body.get("code") or body.get("schema")):
            return 400, {"error": "tool name and source/schema are required"}
        return 200, import_runtime_tool(name, body.get("description", ""), body.get("parameters"))
    if path == "/api/ci/autofix":
        repo = str(body.get("repo", "")).strip()
        if not repo:
            return 400, {"error": "repo is required"}
        return 200, trigger_ci_autofix(repo, cfg=cfg)
    if path == "/api/spec/approve":
        st = get_spec_manager().approve()
        return 200, {"ok": True, "state": st.value}
    if path.startswith("/api/channels/") and path.endswith("/webhook"):
        ch = path.removeprefix("/api/channels/").removesuffix("/webhook")
        return 200, get_channel_gateway(cfg).handle_webhook(ch, body)
    if path == "/mcp":
        return 200, MCPDispatcher().dispatch(body)
    if path == "/api/swarm/dag":
        from ...orchestration.swarm import DAGNode, HeterogeneousSwarm
        raw_nodes = body.get("nodes") or []
        if not raw_nodes:
            return 400, {"error": "nodes list is required"}
        nodes = [DAGNode(**n) for n in raw_nodes]
        res = HeterogeneousSwarm(cfg).run_dag(nodes, goal=body.get("goal", ""))
        return 200, res.to_dict()
    if path == "/api/swarm/race":
        from ...orchestration.swarm import HeterogeneousSwarm
        goal = str(body.get("goal", "")).strip()
        roles = body.get("roles") or ["coder", "debugger"]
        if not goal:
            return 400, {"error": "goal is required"}
        return 200, HeterogeneousSwarm(cfg).race(goal, roles, verify_cmd=body.get("verify_cmd", ""))
    return 404, {"error": f"Not found: {path}"}
