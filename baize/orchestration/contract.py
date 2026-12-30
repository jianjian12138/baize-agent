"""Project contracts, core invariants anchor, PRD, and Ralph loop engine."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class AtomicTask:
    id: str
    title: str
    status: str = "pending"
    evidence: list[str] = field(default_factory=list)


@dataclass
class ProjectContract:
    project: str
    goal: str
    tasks: list[AtomicTask] = field(default_factory=list)


@dataclass
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)


def new_contract(project: str, goal: str, tasks: list[AtomicTask] | None = None) -> ProjectContract:
    return ProjectContract(project, goal, tasks or [])


def save_contract(contract: ProjectContract, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(contract), indent=2, ensure_ascii=False), encoding="utf-8")
    return p


def load_contract(path: str | Path) -> ProjectContract:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return ProjectContract(d["project"], d["goal"], [AtomicTask(**t) for t in d.get("tasks", [])])


def validate_contract(contract: ProjectContract) -> ValidationResult:
    errs = []
    if not contract.project:
        errs.append("missing project")
    for t in contract.tasks:
        if t.status == "done" and not t.evidence:
            errs.append(f"task {t.id} marked done without evidence")
    return ValidationResult(len(errs) == 0, errs)


@dataclass
class CoreInvariantsAnchor:
    invariants: list[str] = field(default_factory=list)


def create_invariants_anchor(invariants: list[str]) -> CoreInvariantsAnchor:
    return CoreInvariantsAnchor(list(invariants))


@dataclass
class UserStory:
    id: str
    title: str
    acceptance: list[str] = field(default_factory=list)


@dataclass
class PRDDocument:
    title: str
    stories: list[UserStory] = field(default_factory=list)


class ProgressJournal:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def append(self, entry: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(entry + "\n")


class RalphLoopEngine:
    def __init__(self, max_iters: int = 5) -> None:
        self.max_iters = max_iters

    def run(self, fn) -> dict[str, Any]:
        for i in range(1, self.max_iters + 1):
            if fn(i):
                return {"ok": True, "iterations": i}
        return {"ok": False, "iterations": self.max_iters}
