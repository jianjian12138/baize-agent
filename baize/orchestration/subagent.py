"""Subagent isolation re-export (pure Python stdlib)."""
from __future__ import annotations

from .team import SubagentDef, build_scoped_registry, load_subagent

__all__ = ["SubagentDef", "load_subagent", "build_scoped_registry"]
