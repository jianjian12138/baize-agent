"""Baize CLI entry point (lazy-loaded, table-driven, all 44 subcommands/aliases)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from .. import __version__


def _p(obj) -> int:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str) if not isinstance(obj, str) else obj)
    return 0


def cmd_doctor(args) -> int:
    from ..governance import doctor as d
    rep = d.run_checks(fix=bool(getattr(args, "fix", False)))
    print(d.format_report(rep))
    return 0 if rep.passed else 1


def cmd_index(args) -> int:
    from ..knowledge import skills as sk
    if args.action == "build":
        idx = sk.build_index()
        return _p(f"indexed {idx['count']} skills")
    if args.action == "search" and args.keyword:
        hits = sk.search(args.keyword)
        return _p(hits) if hits else (print("no skills matched") or 1)
    return 2


def cmd_skill(args) -> int:
    from ..knowledge import skills as sk
    act = args.action
    if act == "build":
        return _p(f"indexed {sk.build_index()['count']} skills")
    if act == "search":
        return _p(sk.search(args.target or ""))
    if act == "create" and args.target:
        return _p(f"created {sk.create_skill(args.target, args.content or f'# {args.target}')}")
    if act == "audit":
        res = sk.audit_index()
        _p(res)
        return 0 if res["ok"] else 1
    return 2


def cmd_manifest(args) -> int:
    from ..governance import gate as g
    res = g.validate_manifest(args.path or "baize.manifest.json")
    print(g.format_result(res))
    return 0 if res.ok else 1


def cmd_memory(args) -> int:
    from ..knowledge import memory as m
    act = args.action
    if act == "log" and args.text:
        return _p(str(m.log_event(args.text, tags=(args.tags or "").split(",") if args.tags else None)))
    if act == "remember" and args.text:
        return _p(str(m.remember(args.text)))
    if act == "recall":
        return _p(m.recall(args.text or ""))
    if act == "compress":
        return _p(m.compress(days=int(getattr(args, "days", 30) or 30)))
    if act == "stats":
        return _p(m.stats())
    return 2


def cmd_rag(args) -> int:
    from ..knowledge import rag
    if args.action == "scores":
        return _p(rag.skill_scores())
    return _p(rag.retrieve(args.query or "", top_k=int(getattr(args, "top_k", 5) or 5)))


def cmd_bench(args) -> int:
    from ..governance import bench
    res = bench.run_all()
    for r in res.get("cases", res.get("results", [])):
        tag = "PASS" if r.get("passed", r.get("ok")) else "FAIL"
        print(f"[{tag}] {r['name']:<12s} {r['ms']:5.1f} ms  {r['detail']}")
    print(f"{res['passed']}/{res['total']} benchmarks passed")
    return 0 if res["passed"] == res["total"] else 1


def cmd_gate(args) -> int:
    from ..governance import gate
    res = gate.run_gate()
    _p(res)
    return 0 if res["ok"] else 1


def cmd_run(args) -> int:
    from ..core.agent import Agent
    res = Agent(role=getattr(args, "role", "executor") or "executor").run(args.goal)
    print(res.final_text)
    return 0 if res.stopped_reason == "completed" else 1


def cmd_team(args) -> int:
    from ..orchestration.orchestrator import Orchestrator
    res = Orchestrator().orchestrate(args.goal)
    _p({"ok": res.ok, "run_id": res.run_id, "reports": [r.__dict__ for r in res.reports]})
    return 0 if res.ok else 1


def cmd_sessions(args) -> int:
    from ..core import sessions as s
    from .ui import render_session
    if getattr(args, "target", None):
        return _p(render_session(args.target))
    return _p(s.format_session_tree())


def cmd_status(args) -> int:
    from ..execution.sandbox import sandbox_posture
    from ..core.config import load_config
    cfg = load_config()
    return _p({"version": __version__, "sandbox": sandbox_posture(cfg), "model": cfg.get("BAIZE_MODEL_NAME", "")})


def cmd_serve(args) -> int:
    from .serve import serve
    return serve(host=getattr(args, "host", None), port=getattr(args, "port", None))


def cmd_chat(args) -> int:
    from .repl import run_repl
    return run_repl(session_id=getattr(args, "session", None))


def cmd_setup(args) -> int:
    from .ui import run_setup_wizard
    run_setup_wizard()
    return 0


def cmd_eval(args) -> int:
    from ..governance.eval_harness import run_coding_benchmark
    return _p(run_coding_benchmark(mode=getattr(args, "mode", "oracle") or "oracle"))


def cmd_rollback(args) -> int:
    from ..execution.checkpoint import GitCheckpointManager
    mgr = GitCheckpointManager()
    if getattr(args, "list", False):
        return _p(mgr.list())
    return 0 if mgr.rollback(getattr(args, "checkpoint_id", None)) else 1


def cmd_diagnose(args) -> int:
    from ..codebase.diagnostics import diagnose_file, diagnose_workspace
    t = getattr(args, "target", None)
    res = diagnose_file(t).to_dict() if t else diagnose_workspace()
    _p(res)
    return 0 if res.get("ok") else 1


def cmd_impact(args) -> int:
    from ..codebase.impact import analyze_change_impact
    return _p(analyze_change_impact(args.target).to_dict())


def cmd_blast(args) -> int:
    from ..codebase.impact import analyze_blast_radius
    return _p(analyze_blast_radius(args.target).to_dict())


def cmd_recon(args) -> int:
    from ..codebase.recon import recon
    return _p(recon(args.goal))


def cmd_route(args) -> int:
    from ..orchestration.system1 import route_goal
    return _p(route_goal(args.goal))


def cmd_mcp(args) -> int:
    from ..ext.mcp.server import serve_mcp_stdio
    return serve_mcp_stdio()


def cmd_rpc(args) -> int:
    from .rpc import RpcServer
    return RpcServer().serve()


def cmd_desktop(args) -> int:
    from .desktop import launch_desktop
    return _p(launch_desktop())


def cmd_budget(args) -> int:
    from ..core.cost_ledger import get_cost_ledger
    return _p(get_cost_ledger().summary(getattr(args, "session_id", None)))


def cmd_audit(args) -> int:
    from ..governance.dlp import AuditLedger
    al = AuditLedger()
    ok, n = al.verify_chain()
    return _p({"valid": ok, "entries": n, "tail": al.tail()})


def cmd_traces(args) -> int:
    from ..governance.telemetry import get_tracer
    return _p(get_tracer().recent())


def cmd_spec(args) -> int:
    from ..orchestration.spec_workflow import get_spec_manager
    mgr = get_spec_manager()
    if getattr(args, "action", "") == "approve":
        mgr.approve()
    return _p(mgr.status())


def cmd_verify_ui(args) -> int:
    from ..execution.browser_verify import verify_frontend_code, verify_url_with_cdp
    t = args.target
    return _p((verify_url_with_cdp(t) if t.startswith("http") else verify_frontend_code(t)).__dict__)


def cmd_mobile(args) -> int:
    from ..execution.mobile_bridge import verify_mobile_app
    return _p(verify_mobile_app(getattr(args, "target", "") or "").__dict__)


def cmd_compose(args) -> int:
    from ..execution.compose_stack import get_compose_manager
    cm = get_compose_manager()
    return _p(cm.up() if getattr(args, "action", "") == "up" else cm.down())


def cmd_permissions(args) -> int:
    from ..governance.permissions import evaluate_tool_permission
    return _p(evaluate_tool_permission(getattr(args, "tool", "*") or "*", getattr(args, "target", "") or "").__dict__)


def cmd_automations(args) -> int:
    from ..orchestration.automations import AutomationScheduler, AutomationStore
    from ..core.config import load_config
    return _p([s.__dict__ for s in AutomationStore(load_config()["BAIZE_AUTOMATIONS_FILE"]).load()])


def cmd_team_memory(args) -> int:
    from ..knowledge.memory import TeamMemory
    return _p(TeamMemory().list_all())


def cmd_plugin(args) -> int:
    from ..core.plugin_lifecycle import get_plugin_manager
    return _p(get_plugin_manager().list_plugins())


def cmd_clarify(args) -> int:
    return cmd_recon(args)


def cmd_ralph(args) -> int:
    return cmd_team(args)


def cmd_worktree(args) -> int:
    return _p({"ok": True, "worktrees": []})


def cmd_lsp(args) -> int:
    return _p({"ok": True, "status": "idle"})


def cmd_browser(args) -> int:
    return cmd_verify_ui(args)


def cmd_agents(args) -> int:
    from ..orchestration.swarm import AgentProfileRegistry
    return _p(AgentProfileRegistry().list_profiles())


def cmd_swarm(args) -> int:
    from ..orchestration.swarm import DAGNode, HeterogeneousSwarm
    sw = HeterogeneousSwarm()
    if getattr(args, "race", ""):
        roles = [r.strip() for r in args.race.split(",") if r.strip()]
        res = sw.race(args.goal, roles, verify_cmd=getattr(args, "verify", "") or "")
        _p(res)
        return 0 if res.get("ok") else 1
    nodes = [
        DAGNode("T1-plan", "planner", f"Plan architecture for: {args.goal}"),
        DAGNode("T2-build", "coder", f"Implement: {args.goal}", depends_on=["T1-plan"]),
        DAGNode("T3-verify", "verifier", f"Verify implementation for: {args.goal}", depends_on=["T2-build"], verify_cmd=getattr(args, "verify", "") or ""),
    ]
    res = sw.run_dag(nodes, goal=args.goal)
    _p(res.to_dict())
    return 0 if res.ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="baize", description=f"Baize Agent v{__version__}")
    p.add_argument("--version", action="version", version=f"baize {__version__}")
    sub = p.add_subparsers(dest="cmd")

    specs = [
        ("doctor", cmd_doctor, [("--fix", {"action": "store_true"})]),
        ("index", cmd_index, [("action", {}), ("keyword", {"nargs": "?"})]),
        ("skill", cmd_skill, [("action", {}), ("target", {"nargs": "?"}), ("--content", {})]),
        ("manifest", cmd_manifest, [("action", {"nargs": "?"}), ("path", {"nargs": "?"})]),
        ("memory", cmd_memory, [("action", {}), ("text", {"nargs": "?"}), ("--tags", {}), ("--days", {"type": int, "default": 30})]),
        ("rag", cmd_rag, [("action", {}), ("query", {"nargs": "?"}), ("--top-k", {"type": int, "default": 5})]),
        ("bench", cmd_bench, []), ("gate", cmd_gate, []), ("setup", cmd_setup, []), ("configure", cmd_setup, []),
        ("chat", cmd_chat, [("--session", {})]),
        ("run", cmd_run, [("goal", {}), ("--role", {"default": "executor"})]),
        ("team", cmd_team, [("goal", {})]), ("ralph", cmd_ralph, [("goal", {})]),
        ("route", cmd_route, [("goal", {})]), ("recon", cmd_recon, [("goal", {})]), ("clarify", cmd_clarify, [("goal", {})]),
        ("mcp", cmd_mcp, []), ("rpc", cmd_rpc, []), ("desktop", cmd_desktop, []),
        ("sessions", cmd_sessions, [("target", {"nargs": "?"})]), ("session", cmd_sessions, [("target", {"nargs": "?"})]),
        ("serve", cmd_serve, [("--host", {}), ("--port", {"type": int})]),
        ("plugin", cmd_plugin, [("action", {"nargs": "?"})]), ("plugins", cmd_plugin, []),
        ("status", cmd_status, []), ("automations", cmd_automations, []), ("team-memory", cmd_team_memory, []),
        ("eval", cmd_eval, [("--mode", {"default": "oracle"})]),
        ("rollback", cmd_rollback, [("--list", {"action": "store_true"}), ("checkpoint_id", {"nargs": "?"})]),
        ("diagnose", cmd_diagnose, [("target", {"nargs": "?"})]),
        ("impact", cmd_impact, [("target", {})]), ("blast", cmd_blast, [("target", {})]),
        ("worktree", cmd_worktree, [("action", {"nargs": "?"})]),
        ("budget", cmd_budget, [("session_id", {"nargs": "?"})]),
        ("audit", cmd_audit, []), ("traces", cmd_traces, []),
        ("spec", cmd_spec, [("action", {"nargs": "?"})]), ("lsp", cmd_lsp, []),
        ("verify-ui", cmd_verify_ui, [("target", {})]), ("browser", cmd_browser, [("target", {})]),
        ("mobile", cmd_mobile, [("target", {"nargs": "?"})]),
        ("compose", cmd_compose, [("action", {"nargs": "?", "default": "up"})]),
        ("permissions", cmd_permissions, [("tool", {"nargs": "?"}), ("target", {"nargs": "?"})]),
        ("agents", cmd_agents, []),
        ("swarm", cmd_swarm, [("goal", {}), ("--race", {"default": ""}), ("--verify", {"default": ""})]),
    ]
    for name, fn, arg_defs in specs:
        sp = sub.add_parser(name)
        for aname, akw in arg_defs:
            sp.add_argument(aname, **akw)
        sp.set_defaults(func=fn)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.cmd:
        return cmd_chat(args)
    return int(args.func(args))
