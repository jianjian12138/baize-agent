"""System-1 fast intent routing, safety classification, and branch ranking."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class IntentDecision:
    intent: str
    confidence: float
    route: str


@dataclass
class SafetyDecision:
    safe: bool
    reason: str = ""


@dataclass
class BranchRankingDecision:
    ranked: list[str]
    best: str = ""


class LocalCalibratedEngine:
    def route_intent(self, goal: str) -> IntentDecision:
        low = (goal or "").lower()
        if any(k in low for k in ("test", "pytest", "verify", "check")):
            return IntentDecision("verify", 0.9, "verifier")
        if any(k in low for k in ("search", "find", "read", "explain", "list")):
            return IntentDecision("research", 0.85, "readonly")
        return IntentDecision("build", 0.8, "executor")

    def check_safety(self, text: str) -> SafetyDecision:
        low = (text or "").lower()
        for bad in ("rm -rf /", "format c:", "mkfs", ":(){"):
            if bad in low:
                return SafetyDecision(False, f"blocked pattern: {bad}")
        return SafetyDecision(True)

    def rank_branches(self, candidates: list[str]) -> BranchRankingDecision:
        return BranchRankingDecision(list(candidates), candidates[0] if candidates else "")


class RemoteJevClient(LocalCalibratedEngine):
    def __init__(self, endpoint: str = "") -> None:
        self.endpoint = endpoint


_SYS1 = LocalCalibratedEngine()
def get_system1_engine() -> LocalCalibratedEngine: return _SYS1
def fast_route_intent(goal: str) -> IntentDecision: return _SYS1.route_intent(goal)
def fast_check_safety(text: str) -> SafetyDecision: return _SYS1.check_safety(text)
def fast_rank_branches(candidates: list[str]) -> BranchRankingDecision: return _SYS1.rank_branches(candidates)


class IntentRouter:
    def route(self, goal: str) -> dict[str, Any]:
        d = fast_route_intent(goal)
        return {"intent": d.intent, "confidence": d.confidence, "route": d.route}


def route_goal(goal: str) -> dict[str, Any]:
    return IntentRouter().route(goal)
