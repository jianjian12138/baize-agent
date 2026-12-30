"""V50 comprehensive tests for core, execution, and Rust native accelerator."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from baize import _native
from baize.core.agent import Agent, Session
from baize.core.autonomy import AutonomyPolicy, build_policy, resolve_mode
from baize.core.component import CompositionKernel, Kind
from baize.core.config import load_config, redact, validate
from baize.core.cost_ledger import CostLedger
from baize.core.llm import LLMClient, ModelSpec
from baize.core.runtime_ctx import FileReadTracker, atomic_write_text, execution_context, open_sqlite
from baize.core.sessions import fork_session, rewind_session
from baize.execution import proc, sandbox
from baize.execution.checkpoint import GitCheckpointManager
from baize.execution.tools import default_registry


def test_native_accelerator_and_fallback():
    v1 = _native.hash_embed("hello world python rust", 64)
    v2 = _native.hash_embed("hello world python", 64)
    assert len(v1) == 64
    assert _native.cosine_f32(v1, v2) > 0.5
    hits = _native.native_grep("baize", "def ", max_hits=10)
    assert hits is None or len(hits) > 0


def test_sqlite_zero_leak_on_windows_cleanup():
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "test.sqlite3"
        with open_sqlite(db) as conn:
            conn.execute("CREATE TABLE t (x INT)")
            conn.execute("INSERT INTO t VALUES (1)")
        ledger = CostLedger(db_path=Path(td) / "cost.sqlite3")
        ledger.record("s1", "gpt-4o", 100, 50)
        assert ledger.summary("s1")["total_tokens"] == 150
    # Reaching here without PermissionError [WinError 32] proves zero handle leaks!


def test_core_agent_loop_and_session_fork_rewind(tmp_path):
    cfg = load_config()
    cfg["BAIZE_PERSISTENCE_DIR"] = str(tmp_path / "p")
    cfg["BAIZE_SESSIONS_DIR"] = str(tmp_path / "s")
    cfg["BAIZE_WORKSPACE_DIR"] = str(tmp_path)

    def transport(url, hdrs, payload, timeout=120.0):
        return 200, {}, json.dumps({"choices": [{"message": {"content": "all done"}}],
                                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})

    client = LLMClient(cfg=cfg, transport=transport, spec=ModelSpec("m", "http://x/v1", "k"))
    res = Agent(cfg=cfg, client=client).run("hello")
    assert res.stopped_reason == "completed"
    assert res.final_text == "all done"

    forked = fork_session(res.session_id, cfg=cfg)
    assert forked != res.session_id
    assert rewind_session(res.session_id, turns=1, cfg=cfg) >= 1


def test_autonomy_composition_and_tools(tmp_path):
    pol = AutonomyPolicy(level="supervised")
    assert not pol.allow("bash", {"command": "ls"})[0]
    assert pol.allow("read_file", {"path": "x"})[0]
    assert resolve_mode({"BAIZE_MODE": "eval"})["loop"] == "programmatic"
    rt = CompositionKernel(load_config()).assemble()
    assert all(rt.get(k) is not None for k in Kind)

    cfg = load_config()
    cfg["BAIZE_WORKSPACE_DIR"] = str(tmp_path)
    reg = default_registry(cfg)
    assert "write_file" in reg.names() and "delegate_agent" in reg.names()
    out = reg.execute("write_file", {"path": "a.txt", "content": "hi"})
    assert "wrote" in out
    assert "hi" in reg.execute("read_file", {"path": "a.txt"})


def test_sandbox_proc_and_redact():
    assert "***REDACTED***" in redact("key=sk-1234567890abcdef")
    c = proc.run(["python", "-c", "print('ok')"], timeout=5.0)
    assert c.returncode == 0 and "ok" in c.stdout
    sp = sandbox.sandbox_posture()
    assert "effective_isolation" in sp
    validate(load_config())
