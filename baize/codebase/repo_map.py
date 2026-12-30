"""Hierarchical L0/L1/L2 RepoMap & AST code context slicer."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .symbol_graph import SymbolGraph, build_workspace_symbol_graph


class RepoMapGenerator:
    def __init__(self, root: str | Path = ".") -> None:
        self.root = Path(root).resolve()

    def generate(self, max_symbols: int = 40) -> str:
        g = build_workspace_symbol_graph(self.root)
        lines = [f"# RepoMap: {self.root.name} ({len(g.nodes)} symbols)"]
        for n in g.top_symbols(max_symbols):
            lines.append(f"- {n.file}:{n.line} {n.kind} {n.name}")
        return "\n".join(lines)


class HierarchicalRepoMap:
    def __init__(self, root: str | Path = ".") -> None:
        self.root = Path(root).resolve()

    def render(self, level: str = "L1") -> dict[str, Any]:
        g: SymbolGraph = build_workspace_symbol_graph(self.root)
        files = sorted({n.file for n in g.nodes.values()})
        return {
            "level": level,
            "root": str(self.root),
            "files": len(files),
            "symbols": len(g.nodes),
            "top": [n.to_dict() for n in g.top_symbols(25)],
        }


def generate_workspace_repo_map(root: str | Path = ".", max_symbols: int = 40) -> str:
    return RepoMapGenerator(root).generate(max_symbols=max_symbols)


def get_hierarchical_repo_map(root: str | Path = ".", level: str = "L1") -> dict[str, Any]:
    return HierarchicalRepoMap(root).render(level=level)


def slice_code_context(path: str | Path, line: int, radius: int = 20) -> str:
    p = Path(path)
    if not p.is_file():
        return ""
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    lo = max(0, line - 1 - radius)
    hi = min(len(lines), line + radius)
    return "\n".join(f"{i+1}: {lines[i]}" for i in range(lo, hi))
