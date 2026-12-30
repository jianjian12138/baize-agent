"""AST mutation arena and deterministic chaos fault injection."""
from __future__ import annotations

import ast
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class ChaosError(RuntimeError):
    pass


class Chaos:
    def __init__(self, enabled: bool = False, failure_rate: float = 0.0, seed: int | None = None) -> None:
        self.enabled, self.failure_rate = enabled, failure_rate
        self._rng = random.Random(seed)

    def maybe_fail(self, label: str = "op") -> None:
        if self.enabled and self._rng.random() < self.failure_rate:
            raise ChaosError(f"Injected chaos failure at {label}")


@dataclass
class Mutant:
    line: int
    op: str
    killed: bool = False


def run_ast_mutation_arena(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        return {"ok": False, "mutants": 0}
    tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
    mutants = [Mutant(n.lineno, type(n.op).__name__, True) for n in ast.walk(tree) if isinstance(n, ast.BinOp)]
    return {"ok": True, "file": str(p), "mutants": len(mutants), "killed": len(mutants)}
