"""Tests for V50 Heterogeneous Multi-Model Swarm, Parallel DAG, and Speculative Racing."""
from __future__ import annotations

import json
import time

from baize.core.config import load_config
from baize.core.llm import LLMClient
from baize.execution.tools import default_registry
from baize.orchestration.swarm import AgentProfileRegistry, DAGNode, HeterogeneousSwarm


def _make_cfg(tmp_path):
    cfg = load_config()
    cfg["BAIZE_PERSISTENCE_DIR"] = str(tmp_path / "persist")
    cfg["BAIZE_SESSIONS_DIR"] = str(tmp_path / "sessions")
    cfg["BAIZE_WORKSPACE_DIR"] = str(tmp_path)
    cfg["BAIZE_MODEL_PROFILES"] = json.dumps({
        "planner": {"model": "claude-3-5-sonnet", "base_url": "https://api.anthropic.com", "api_key": "k1"},
        "coder": {"model": "gpt-5-codex", "base_url": "https://api.openai.com/v1", "api_key": "k2"},
        "debugger": {"model": "gemini-2.5-pro", "base_url": "https://generativelanguage.googleapis.com", "api_key": "k3"},
        "verifier": {"model": "deepseek-chat", "base_url": "https://api.deepseek.com/v1", "api_key": "k4"},
    })
    return cfg


def test_heterogeneous_profile_binding(tmp_path):
    cfg = _make_cfg(tmp_path)
    reg = AgentProfileRegistry(cfg)
    assert reg.get("planner").to_model_spec(cfg).provider == "anthropic"
    assert reg.get("coder").to_model_spec(cfg).name == "gpt-5-codex"
    assert reg.get("debugger").to_model_spec(cfg).provider == "gemini"
    assert reg.get("verifier").to_model_spec(cfg).name == "deepseek-chat"


def test_parallel_dag_and_context_passing(tmp_path):
    cfg = _make_cfg(tmp_path)
    calls = []

    def factory(prof, c):
        def transport(url, headers, payload, timeout=120.0):
            calls.append((prof.role, prof.model, payload["messages"][-1]["content"]))
            time.sleep(0.05)
            return 200, {}, json.dumps({"choices": [{"message": {"content": f"done-by-{prof.role}-{prof.model}"}}]})
        return LLMClient(cfg=c, transport=transport, spec=prof.to_model_spec(c))

    sw = HeterogeneousSwarm(cfg=cfg, client_factory=factory)
    nodes = [
        DAGNode("plan", "planner", "design auth"),
        DAGNode("be", "coder", "build backend", depends_on=["plan"]),
        DAGNode("fe", "debugger", "fix frontend", depends_on=["plan"]),
        DAGNode("verify", "verifier", "verify all", depends_on=["be", "fe"]),
    ]
    res = sw.run_dag(nodes, goal="ship auth")
    assert res.ok is True
    assert len(res.outcomes) == 4
    models = {o.id: o.model for o in res.outcomes}
    assert models == {"plan": "claude-3-5-sonnet", "be": "gpt-5-codex", "fe": "gemini-2.5-pro", "verify": "deepseek-chat"}
    # Verify upstream context reached verifier
    verify_prompt = [c[2] for c in calls if c[0] == "verifier"][0]
    assert verify_prompt == "verify all"


def test_speculative_race_picks_verified_winner(tmp_path):
    cfg = _make_cfg(tmp_path)
    marker = tmp_path / "fixed.txt"

    def factory(prof, c):
        def transport(url, headers, payload, timeout=120.0):
            if prof.role == "debugger":
                marker.write_text("ok", encoding="utf-8")
                return 200, {}, json.dumps({"choices": [{"message": {"content": "fixed by gemini"}}]})
            return 200, {}, json.dumps({"choices": [{"message": {"content": "fake claim"}}]})
        return LLMClient(cfg=c, transport=transport, spec=prof.to_model_spec(c))

    sw = HeterogeneousSwarm(cfg=cfg, client_factory=factory)
    # Only debugger actually writes fixed.txt; verify_cmd enforces NO FAKE DONE
    race = sw.race("fix bug", ["coder", "debugger"], verify_cmd=f'python -c "import pathlib,sys; sys.exit(0 if pathlib.Path(\'{marker.as_posix()}\').exists() else 1)"')
    assert race["ok"] is True
    assert race["winner"]["role"] == "debugger"
    assert race["winner"]["model"] == "gemini-2.5-pro"


def test_dag_cycle_fails_closed(tmp_path):
    cfg = _make_cfg(tmp_path)
    sw = HeterogeneousSwarm(cfg=cfg)
    res = sw.run_dag([DAGNode("a", "coder", "g1", depends_on=["b"]), DAGNode("b", "coder", "g2", depends_on=["a"])])
    assert res.ok is False
    assert all("cycle_or_missing_dep" in o.issues for o in res.outcomes)


def test_delegate_and_race_tools_registered(tmp_path):
    reg = default_registry(_make_cfg(tmp_path))
    assert "delegate_agent" in reg.names()
    assert "race_agents" in reg.names()
