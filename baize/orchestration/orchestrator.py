"""Director -> Executor -> Verifier DAG orchestrator with machine checks."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.agent import Agent
from ..core.config import load_config
from ..execution import proc as proc_mod
from .run_ledger import RunLedger


@dataclass
class SubtaskReport:
    id: str
    status: str
    summary: str = ""
    evidence: list[str] = field(default_factory=list)


@dataclass
class OrchestrationResult:
    ok: bool
    goal: str
    reports: list[SubtaskReport] = field(default_factory=list)
    run_id: str = ""


def run_checks(files: list[str] | None = None, commands: list[str] | None = None,
               cwd: str | Path = ".") -> tuple[bool, list[str]]:
    issues: list[str] = []
    root = Path(cwd)
    for f in files or []:
        if not (root / f).exists() and not Path(f).exists():
            issues.append(f"missing file: {f}")
    for cmd in commands or []:
        res = proc_mod.run(cmd, cwd=root, shell=True, timeout=60.0)
        if res.returncode != 0:
            issues.append(f"command failed ({res.returncode}): {cmd}")
    return len(issues) == 0, issues


class Orchestrator:
    def __init__(self, cfg: dict | None = None, client: Any = None) -> None:
        self.cfg = cfg or load_config()
        self.client = client

    def spawn_subagent(self, defn: Any, goal: str, client: Any = None) -> str:
        try:
            return defn.run(goal, cfg=self.cfg, client=client or self.client)
        except Exception as e:
            return f"subagent failed: {e}"

    def orchestrate(self, goal: str, verify_cmd: str = "") -> OrchestrationResult:
        ledger = RunLedger(cfg=self.cfg)
        ledger.record("plan_created", {"goal": goal})
        res = Agent(role="executor", cfg=self.cfg, client=self.client).run(goal)
        ok, issues = run_checks(commands=[verify_cmd] if verify_cmd else [], cwd=self.cfg.get("BAIZE_WORKSPACE_DIR", "."))
        rep = SubtaskReport("T1", "pass" if (res.stopped_reason == "completed" and ok) else "fail", res.final_text, issues)
        ledger.record("task_finished", {"status": rep.status})
        return OrchestrationResult(rep.status == "pass", goal, [rep], ledger.run_id)


def render_prd(goal: str, tasks: list[str] | None = None) -> str:
    items = "\n".join(f"- [ ] {t}" for t in (tasks or [goal]))
    return f"# PRD: {goal}\n\n{items}\n"
