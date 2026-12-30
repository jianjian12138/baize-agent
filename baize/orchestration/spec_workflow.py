"""Spec-driven read-only hard-gate workflow manager."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class SpecState(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    EXECUTING = "executing"
    DONE = "done"


class SpecWorkflowManager:
    def __init__(self) -> None:
        self.state = SpecState.DRAFT
        self.spec_text = ""

    def submit_spec(self, text: str) -> SpecState:
        self.spec_text = text
        self.state = SpecState.DRAFT
        return self.state

    def approve(self) -> SpecState:
        self.state = SpecState.APPROVED
        return self.state

    def allow_mutation(self) -> tuple[bool, str]:
        if self.state in (SpecState.APPROVED, SpecState.EXECUTING):
            return True, ""
        return False, f"Spec hard-gate: state is {self.state.value}, must be approved before mutating"

    def status(self) -> dict[str, Any]:
        return {"state": self.state.value, "has_spec": bool(self.spec_text)}


_SPEC_MGR = SpecWorkflowManager()
def get_spec_manager() -> SpecWorkflowManager: return _SPEC_MGR
