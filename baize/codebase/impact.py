"""Blast radius analyzer, test-impact matrix, and unified change-impact report."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from .workspace_search import find_workspace_files, grep_workspace


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class CallerReference:
    file: str
    line: int
    snippet: str


@dataclass
class BlastRadiusReport:
    target: str
    risk: RiskLevel
    callers: list[CallerReference] = field(default_factory=list)
    affected_files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["risk"] = self.risk.value
        return d


class BlastRadiusAnalyzer:
    def __init__(self, root: str | Path = ".") -> None:
        self.root = Path(root).resolve()

    def analyze(self, target: str) -> BlastRadiusReport:
        token = Path(target).stem if ("/" in target or "\\" in target or target.endswith(".py")) else target
        hits = grep_workspace(self.root, token, max_hits=100)
        callers: list[CallerReference] = []
        files: set[str] = set()
        for h in hits:
            parts = h.split(":", 2)
            if len(parts) == 3:
                callers.append(CallerReference(parts[0], int(parts[1]), parts[2]))
                files.add(parts[0])
        n = len(files)
        risk = RiskLevel.CRITICAL if n >= 20 else (RiskLevel.HIGH if n >= 10 else (RiskLevel.MEDIUM if n >= 3 else RiskLevel.LOW))
        return BlastRadiusReport(target, risk, callers, sorted(files))


def analyze_blast_radius(target: str, root: str | Path = ".") -> BlastRadiusReport:
    return BlastRadiusAnalyzer(root).analyze(target)


@dataclass
class TestImpactResult:
    target: str
    impacted_tests: list[str] = field(default_factory=list)


class TestImpactMatrix:
    def __init__(self, root: str | Path = ".") -> None:
        self.root = Path(root).resolve()

    def impacted(self, target: str) -> TestImpactResult:
        stem = Path(target).stem
        tests = [f for f in find_workspace_files(self.root, "*test_*.py") if stem in f]
        if not tests:
            hits = grep_workspace(self.root, stem, max_hits=50)
            tests = sorted({h.split(":", 1)[0] for h in hits if "test_" in h.split(":", 1)[0]})
        return TestImpactResult(target, tests)


def analyze_test_impact(target: str, root: str | Path = ".") -> TestImpactResult:
    return TestImpactMatrix(root).impacted(target)


@dataclass
class ChangeImpactReport:
    blast: BlastRadiusReport
    tests: TestImpactResult

    def to_dict(self) -> dict[str, Any]:
        return {"blast": self.blast.to_dict(), "tests": asdict(self.tests)}


def analyze_change_impact(target: str, root: str | Path = ".") -> ChangeImpactReport:
    return ChangeImpactReport(analyze_blast_radius(target, root), analyze_test_impact(target, root))
