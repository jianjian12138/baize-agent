"""Observability metrics, spans, and workspace profiling."""
from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from ..codebase.workspace_search import find_workspace_files


@dataclass
class Span:
    name: str
    start: float = field(default_factory=time.perf_counter)
    duration_ms: float = 0.0


class Observability:
    def __init__(self) -> None:
        self.counters: dict[str, int] = {}
        self.spans: list[Span] = []

    def inc(self, name: str, delta: int = 1) -> None:
        self.counters[name] = self.counters.get(name, 0) + delta

    def snapshot(self) -> dict[str, Any]:
        return {"counters": dict(self.counters), "spans": len(self.spans)}

    def prometheus_text(self) -> str:
        return "\n".join(f"baize_{k.replace('.','_')} {v}" for k, v in sorted(self.counters.items())) + "\n"


obs = Observability()


@contextlib.contextmanager
def measure_step(name: str) -> Iterator[Span]:
    sp = Span(name)
    try:
        yield sp
    finally:
        sp.duration_ms = (time.perf_counter() - sp.start) * 1000.0
        obs.spans.append(sp)


def profile_workspace(root: str | Path = ".") -> dict[str, Any]:
    files = find_workspace_files(root)
    return {"files": len(files), "python_files": sum(1 for f in files if f.endswith(".py"))}
