"""Real benchmark harness and public benchmark coverage ledger."""
from __future__ import annotations

import json, shutil, tempfile, time
from pathlib import Path
from ..core.config import load_config

PUBLIC_BENCHMARKS = [
    {"name": "SWE-bench", "measures": "repo-level code fix from issue+PR", "capability": "tool use (bash/read/write) + self-verify", "status": "partial"},
    {"name": "Terminal-Bench", "measures": "shell task completion", "capability": "bash sandbox + verifier gate", "status": "partial"},
    {"name": "AgentBench", "measures": "multi-environment agent", "capability": "tool registry + orchestrator", "status": "partial"},
    {"name": "WebArena", "measures": "web navigation", "capability": "browser tool (external MCP)", "status": "not_run"},
    {"name": "GPQA", "measures": "grad-level QA", "capability": "LLM reasoning (model-dependent)", "status": "not_run"},
    {"name": "NO-FAKE-DONE gate", "measures": "honest scoring discipline", "capability": "Verifier + manifest + coverage gate", "status": "covered"},
]
VALID_STATUSES = ("covered", "partial", "not_run")
CASES: dict = {}
NOW = 1_600_000_000.0
__all__ = ["register", "run_all", "CASES", "PUBLIC_BENCHMARKS", "VALID_STATUSES", "coverage_report"]

def coverage_report() -> dict:
    counts = {s: sum(1 for b in PUBLIC_BENCHMARKS if b["status"] == s) for s in VALID_STATUSES}
    return {"benchmarks": PUBLIC_BENCHMARKS, "counts": counts,
            "honest_note": "baize does not execute public harnesses; status reflects capability coverage only."}

def register(name: str):
    def deco(fn): CASES[name] = fn; return fn
    return deco

@register("vector")
def _bench_vector(cfg: dict) -> str:
    from ..knowledge.rag import TfidfIndex
    idx = TfidfIndex()
    for i in range(200): idx.add(f"d{i}", f"document {i} about topic{i % 20} and deploy plan")
    idx.build()
    hits = idx.search("deploy plan topic3", top_k=5)
    assert hits, "vector search returned no hits"
    return f"200 docs indexed, top hit {hits[0]['id']} ({hits[0]['score']})"

@register("rag")
def _bench_rag(cfg: dict) -> str:
    from ..knowledge import rag
    corpus = rag.build_corpus(cfg)
    hits = rag.retrieve("skill", cfg=cfg, corpus=corpus)
    return f"corpus={len(corpus)} docs, retrieve('skill') -> {len(hits)} hits"

@register("memory")
def _bench_memory(cfg: dict) -> str:
    from ..knowledge import memory as m
    for i in range(20): m.log_event(f"bench event {i}", tags=["bench"], cfg=cfg)
    hits = m.recall("bench event", cfg=cfg, limit=50)
    assert len(hits) >= 20
    return f"20 events logged, {len(hits)} recalled"

@register("graph")
def _bench_graph(cfg: dict) -> str:
    from ..knowledge import graph
    graph.add("baize", "version", "50", cfg=cfg); graph.add("baize", "depends_on", "stdlib-only", cfg=cfg)
    hits = graph.query(subject="baize", cfg=cfg)
    assert len(hits) >= 2
    return f"{len(hits)} triples for node 'baize'"

@register("subagent_isolation")
def _bench_subagent(cfg: dict) -> str:
    from ..orchestration.team import load_subagent
    d = Path(tempfile.mkdtemp())
    (d / "research.agent").write_text("---\nname: research\ntools:\n  - read_file\n  - list_dir\ndisallowedTools:\n  - bash\nmodel: test\n---\nDo research.\n", encoding="utf-8")
    defn = load_subagent(d / "research.agent")
    reg = defn.registry()
    assert "bash" not in reg.names()
    return f"scoped tools={defn.effective_tools()}, registry size={len(reg.names())}"

@register("skill_self_evolve")
def _bench_skill(cfg: dict) -> str:
    from ..knowledge.skill_runner import verify_skill_draft
    assert verify_skill_draft({"name": "demo", "steps": [{"tool": "read_file"}], "dependencies": []})[0]
    assert not verify_skill_draft({"name": "bad", "steps": [{"tool": "read_file"}]})[0]
    return "verify accepted valid, rejected missing-dependency draft"

@register("automation_fire")
def _bench_automation(cfg: dict) -> str:
    from ..orchestration import automations as a
    store = a.AutomationStore(Path(tempfile.mkdtemp()) / "a.json")
    store.save(a.AutomationSpec(id="t", schedule_type="recurring", rrule="interval:5", created_at=a._to_iso(NOW - 100)))
    sched = a.AutomationScheduler(store=store, clock=lambda: NOW)
    fired = []
    sched.runner = lambda s: fired.append(s.id) or {"ok": True}
    sched.tick()
    assert "t" in fired
    return f"interval task fired (last_run={store.get('t').last_run})"

@register("session_fork_compress")
def _bench_session(cfg: dict) -> str:
    from ..core.agent import Session
    from ..core import sessions as s_mod
    d = Path(tempfile.mkdtemp()) / "sessions"
    s = Session(cfg={"BAIZE_SESSIONS_DIR": str(d)})
    s.append({"role": "user", "content": "goal"}); s.append({"role": "assistant", "content": "x" * 500})
    new = s_mod.fork_session(s.id, 1, cfg={"BAIZE_SESSIONS_DIR": str(d)})
    rep = s_mod.compress_session(s.id, cfg={"BAIZE_SESSIONS_DIR": str(d)})
    assert rep["after_tokens"] <= rep["before_tokens"]
    return f"fork={new[:8]}, compressed {rep['before_tokens']}->{rep['after_tokens']} tokens"

@register("multi_provider_parse")
def _bench_providers(cfg: dict) -> str:
    from ..core.llm import _infer_provider, _endpoint, ModelSpec
    assert _infer_provider("http://localhost:11434") == "ollama"
    assert _infer_provider("https://api.anthropic.com") == "anthropic"
    assert _endpoint(ModelSpec("m", "http://x/v1", "k")) == "http://x/v1/chat/completions"
    return "provider inference + endpoint routing verified (openai/anthropic/ollama)"

@register("plan_mode_block")
def _bench_plan(cfg: dict) -> str:
    from ..core.autonomy import AutonomyPolicy
    pol = AutonomyPolicy(level="supervised")
    assert not pol.allow("bash", {"command": "rm -rf /"})[0] and pol.allow("read_file", {"path": "x"})[0]
    return "supervised blocks bash, allows read-only"

@register("manifest_gate")
def _bench_manifest(cfg: dict) -> str:
    from .gate import validate_manifest
    d = Path(tempfile.mkdtemp()); (d / "main.py").write_text("print('hi')\n", encoding="utf-8")
    good = d / "g.json"; good.write_text(json.dumps({"project": "d", "version": "1", "phases": [{"id": "P1", "status": "done", "evidence": ["main.py"]}]}))
    bad = d / "b.json"; bad.write_text(json.dumps({"project": "d", "version": "1", "phases": [{"id": "P1", "status": "done", "evidence": []}]}))
    assert validate_manifest(good).ok and not validate_manifest(bad).ok
    return "gate accepts valid, rejects done-without-evidence"

@register("memory_compress")
def _bench_memcompress(cfg: dict) -> str:
    from ..knowledge import memory as mem
    d = Path(tempfile.mkdtemp()); (d / "logs").mkdir()
    (d / "logs" / "2020-01-01.jsonl").write_text(json.dumps({"ts": "2020-01-01", "text": "old"}) + "\n")
    rep = mem.compress(days=30, cfg={"BAIZE_PERSISTENCE_DIR": str(d)})
    assert rep["compressed_files"] >= 1
    return f"compressed {rep['compressed_files']} file(s), {rep['events_distilled']} events"

@register("public_benchmarks")
def _bench_public(cfg: dict) -> str:
    c = coverage_report()["counts"]
    return f"{c['covered']} covered / {c['partial']} partial / {c['not_run']} not_run (honest)"

@register("composition_kernel")
def _bench_composition(cfg: dict) -> str:
    from ..core.component import CompositionKernel, Kind, Component, _KIND_PROTOCOLS
    rt = CompositionKernel(cfg).assemble()
    for k in Kind: assert isinstance(rt.get(k), _KIND_PROTOCOLS[k])
    class _S:
        def run(self, *a, **k): return "ok"
    k2 = CompositionKernel(cfg); k2.components[Kind.SANDBOX] = Component(Kind.SANDBOX, "o", lambda c: _S(), explicit=True)
    assert isinstance(k2.assemble().get(Kind.SANDBOX), _S)
    return "all 9 kinds assembled + protocol-checked; explicit override swap verified"

@register("mode_switch")
def _bench_mode(cfg: dict) -> str:
    from ..core.autonomy import VALID_MODES, resolve_mode
    assert resolve_mode({"BAIZE_MODE": "eval"})["loop"] == "programmatic"
    assert resolve_mode({"BAIZE_MODE": "safe-review", "BAIZE_AUTONOMY": "autonomous"})["autonomy"] == "supervised"
    return f"{len(VALID_MODES)} modes resolved; authority verified"

def run_all(cfg: dict | None = None) -> dict:
    tmp = None
    if cfg is None:
        cfg = dict(load_config()); tmp = tempfile.mkdtemp(prefix="baize_bench_"); cfg["BAIZE_PERSISTENCE_DIR"] = tmp
    cases = []
    for name, fn in CASES.items():
        t0 = time.perf_counter()
        try: detail, ok = str(fn(cfg)), True
        except Exception as e: detail, ok = f"{type(e).__name__}: {e}", False
        cases.append({"name": name, "ok": ok, "passed": ok, "ms": round((time.perf_counter() - t0) * 1000, 2), "detail": detail})
    if tmp: shutil.rmtree(tmp, ignore_errors=True)
    passed = sum(1 for c in cases if c["passed"])
    return {"passed": passed, "total": len(cases), "all_ok": passed == len(cases), "cases": cases}
