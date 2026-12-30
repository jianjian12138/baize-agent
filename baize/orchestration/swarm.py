"""Heterogeneous multi-model agent swarm: role-bound models, parallel DAG & speculative racing."""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..core.agent import Agent
from ..core.config import load_config
from ..core.llm import LLMClient, ModelSpec, _infer_provider
from ..execution import proc as proc_mod
from .orchestrator import run_checks
from .run_ledger import RunLedger
from .team import build_scoped_registry


@dataclass
class AgentProfile:
    role: str
    description: str = ""
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    provider: str = ""
    tools: list[str] = field(default_factory=list)
    disallowed_tools: list[str] = field(default_factory=list)
    system_prompt: str = ""
    max_steps: int = 16

    def to_model_spec(self, fallback_cfg: dict) -> ModelSpec | None:
        base = self.base_url or str(fallback_cfg.get("BAIZE_MODEL_BASE_URL", "")).strip()
        name = self.model or str(fallback_cfg.get("BAIZE_MODEL_NAME", "")).strip()
        key = self.api_key or str(fallback_cfg.get("BAIZE_MODEL_API_KEY", "")).strip()
        if not (base or name):
            return None
        prov = self.provider or _infer_provider(base)
        return ModelSpec(name=name or "gpt-4o-mini", base_url=base, api_key=key, provider=prov)


_BUILTIN_PROFILES: dict[str, AgentProfile] = {
    "planner": AgentProfile(
        role="planner",
        description="Complex architecture & task DAG decomposition (read-only)",
        tools=["read_file", "list_dir", "grep_search", "find_files", "blast_radius", "diagnostics"],
        system_prompt="You are a Principal Architect. Analyze the codebase and decompose goals into clear, minimal, verifiable steps.",
    ),
    "coder": AgentProfile(
        role="coder",
        description="High-precision code generation & multi-file refactoring",
        system_prompt="You are a Staff Software Engineer. Write clean, minimal, production-grade code and verify with diagnostics.",
    ),
    "debugger": AgentProfile(
        role="debugger",
        description="Root-cause analysis & complex bug fixing across logs/stacktraces",
        system_prompt="You are a Systems Debugger. Trace root causes from evidence, fix minimally, and add regression tests.",
    ),
    "verifier": AgentProfile(
        role="verifier",
        description="Independent adversarial verification (NO FAKE DONE)",
        tools=["read_file", "list_dir", "grep_search", "bash", "diagnostics", "blast_radius"],
        system_prompt="You are an Independent Verifier. Never trust claims without running commands and checking files.",
    ),
}


class AgentProfileRegistry:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.profiles: dict[str, AgentProfile] = {k: AgentProfile(**asdict(v)) for k, v in _BUILTIN_PROFILES.items()}
        self._load_external()

    def _load_external(self) -> None:
        ws = Path(self.cfg.get("BAIZE_WORKSPACE_DIR", "."))
        candidates = [ws / ".baize" / "agents.json"]
        for p in candidates:
            if p.is_file():
                try:
                    self._merge(json.loads(p.read_text(encoding="utf-8")))
                except Exception:
                    pass
        raw = str(self.cfg.get("BAIZE_MODEL_PROFILES", "")).strip()
        if raw:
            try:
                self._merge(json.loads(raw))
            except Exception:
                pass

    def _merge(self, data: Any) -> None:
        items = data.items() if isinstance(data, dict) else [(x.get("role", ""), x) for x in data if isinstance(x, dict)]
        for role, spec in items:
            if not role or not isinstance(spec, dict):
                continue
            base = self.profiles.get(role, AgentProfile(role=role))
            for f in ("description", "model", "base_url", "api_key", "provider", "system_prompt"):
                if f in spec and spec[f] is not None:
                    setattr(base, f, str(spec[f]))
            if "tools" in spec and isinstance(spec["tools"], list):
                base.tools = [str(t) for t in spec["tools"]]
            if "disallowed_tools" in spec and isinstance(spec["disallowed_tools"], list):
                base.disallowed_tools = [str(t) for t in spec["disallowed_tools"]]
            if "max_steps" in spec:
                base.max_steps = int(spec["max_steps"])
            self.profiles[role] = base

    def get(self, role: str) -> AgentProfile:
        return self.profiles.get(role) or AgentProfile(role=role)

    def list_profiles(self) -> list[dict[str, Any]]:
        return [
            {"role": p.role, "model": p.model or "(default)", "provider": p.provider or "(auto)",
             "description": p.description, "tools": p.tools or ["*"]}
            for p in self.profiles.values()
        ]


@dataclass
class DAGNode:
    id: str
    role: str
    goal: str
    depends_on: list[str] = field(default_factory=list)
    verify_cmd: str = ""
    verify_files: list[str] = field(default_factory=list)


@dataclass
class NodeOutcome:
    id: str
    role: str
    model: str
    ok: bool
    summary: str
    steps: int = 0
    tool_calls: int = 0
    duration_ms: float = 0.0
    issues: list[str] = field(default_factory=list)


@dataclass
class SwarmResult:
    ok: bool
    goal: str
    run_id: str
    outcomes: list[NodeOutcome] = field(default_factory=list)
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "goal": self.goal, "run_id": self.run_id,
                "duration_ms": round(self.duration_ms, 2),
                "outcomes": [asdict(o) for o in self.outcomes]}


class HeterogeneousSwarm:
    """Coordinates heterogeneous model-per-role agents across parallel DAGs & speculative races."""

    def __init__(self, cfg: dict | None = None, registry: AgentProfileRegistry | None = None,
                 client_factory: Any = None) -> None:
        self.cfg = cfg or load_config()
        self.profiles = registry or AgentProfileRegistry(self.cfg)
        self.client_factory = client_factory

    def _build_agent(self, role: str) -> tuple[Agent, str]:
        prof = self.profiles.get(role)
        spec = prof.to_model_spec(self.cfg)
        client = self.client_factory(prof, self.cfg) if self.client_factory else LLMClient(cfg=self.cfg, spec=spec)
        reg = build_scoped_registry(prof.tools or None, disallowed=prof.disallowed_tools, cfg=self.cfg)
        local_cfg = {**self.cfg, "BAIZE_AGENT_MAX_STEPS": str(prof.max_steps)}
        model_label = spec.name if spec else "(unconfigured)"
        return Agent(role=prof.role, cfg=local_cfg, client=client, registry=reg), model_label

    def run_node(self, node: DAGNode, upstream: dict[str, NodeOutcome] | None = None) -> NodeOutcome:
        t0 = time.perf_counter()
        prof = self.profiles.get(node.role)
        agent, model_label = self._build_agent(node.role)
        ctx_lines = [prof.system_prompt] if prof.system_prompt else []
        for dep_id in node.depends_on:
            if upstream and dep_id in upstream:
                up = upstream[dep_id]
                ctx_lines.append(f"[Upstream {dep_id} ({up.role}/{up.model}) ok={up.ok}]: {up.summary[:800]}")
        try:
            res = agent.run(node.goal, extra_system="\n\n".join(ctx_lines))
            ok_agent = res.stopped_reason == "completed"
            summary = res.final_text
            steps, tcs = res.steps, res.tool_calls
        except Exception as e:
            ok_agent, summary, steps, tcs = False, f"Agent error: {e}", 0, 0

        ws = self.cfg.get("BAIZE_WORKSPACE_DIR", ".")
        ok_chk, issues = run_checks(files=node.verify_files, commands=[node.verify_cmd] if node.verify_cmd else [], cwd=ws)
        if not ok_agent and not issues:
            issues.append(f"agent stopped with: {summary[:120]}")
        return NodeOutcome(
            id=node.id, role=node.role, model=model_label, ok=(ok_agent and ok_chk),
            summary=summary, steps=steps, tool_calls=tcs,
            duration_ms=round((time.perf_counter() - t0) * 1000.0, 2), issues=issues,
        )

    def run_dag(self, nodes: list[DAGNode], goal: str = "", max_workers: int = 4) -> SwarmResult:
        t0 = time.perf_counter()
        ledger = RunLedger(cfg=self.cfg)
        ledger.record("swarm_dag_started", {"goal": goal, "nodes": [n.id for n in nodes]})
        pending = {n.id: n for n in nodes}
        done: dict[str, NodeOutcome] = {}
        ordered: list[NodeOutcome] = []

        while pending:
            ready = [n for n in pending.values() if all(d in done for d in n.depends_on)]
            if not ready:
                # Cycle or missing dependency -> fail-closed
                for nid, n in pending.items():
                    out = NodeOutcome(nid, n.role, "", False, "Unresolvable DAG dependency", issues=["cycle_or_missing_dep"])
                    done[nid] = out
                    ordered.append(out)
                break
            with ThreadPoolExecutor(max_workers=min(max_workers, len(ready))) as ex:
                futs = {ex.submit(self.run_node, n, done): n.id for n in ready}
                for fut in as_completed(futs):
                    nid = futs[fut]
                    out = fut.result()
                    done[nid] = out
                    ordered.append(out)
                    pending.pop(nid, None)
                    ledger.record("swarm_node_done", {"id": nid, "role": out.role, "model": out.model, "ok": out.ok})

        all_ok = bool(ordered) and all(o.ok for o in ordered)
        return SwarmResult(all_ok, goal, ledger.run_id, ordered, round((time.perf_counter() - t0) * 1000.0, 2))

    def race(self, goal: str, roles: list[str], verify_cmd: str = "") -> dict[str, Any]:
        """Speculative multi-model race: run multiple heterogeneous agents in parallel, verify, pick best."""
        t0 = time.perf_counter()
        nodes = [DAGNode(id=f"race-{i}-{r}", role=r, goal=goal, verify_cmd=verify_cmd) for i, r in enumerate(roles)]
        res = self.run_dag(nodes, goal=f"race:{goal}", max_workers=max(1, len(nodes)))
        winners = [o for o in res.outcomes if o.ok]
        winners.sort(key=lambda o: (o.steps, o.duration_ms))
        best = winners[0] if winners else (res.outcomes[0] if res.outcomes else None)
        return {
            "ok": bool(winners),
            "winner": asdict(best) if best else None,
            "candidates": [asdict(o) for o in res.outcomes],
            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
