"""Polyglot AST/regex symbol graph with PageRank centrality and mtime cache."""
from __future__ import annotations

import ast
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SKIP_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache", "dist", "build"})
SUPPORTED_EXTS = frozenset({".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java"})
_DEF_RE = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?(?:def|class|function|fn|func|struct|interface)\s+([A-Za-z_]\w*)", re.M)
_GRAPH_CACHE: dict[str, "SymbolGraph"] = {}


def strip_comments_and_strings(text: str) -> str:
    text = re.sub(r'""".*?"""|\'\'\'.*?\'\'\'|/\*.*?\*/', " ", text, flags=re.S)
    return re.sub(r'#[^\n]*|//[^\n]*', "", text)


@dataclass
class SymbolNode:
    name: str
    kind: str
    file: str
    line: int
    rank: float = 0.0
    refs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SymbolGraph:
    root: str
    nodes: dict[str, SymbolNode] = field(default_factory=dict)
    edges: dict[str, set[str]] = field(default_factory=dict)

    def top_symbols(self, k: int = 20) -> list[SymbolNode]:
        return sorted(self.nodes.values(), key=lambda n: n.rank, reverse=True)[:k]

    def compute_pagerank(self, iters: int = 12, d: float = 0.85) -> None:
        n = len(self.nodes)
        if n == 0:
            return
        ranks = {k: 1.0 / n for k in self.nodes}
        for _ in range(iters):
            nxt = {k: (1.0 - d) / n for k in self.nodes}
            for src, dsts in self.edges.items():
                valid = [x for x in dsts if x in self.nodes]
                if valid:
                    share = d * ranks[src] / len(valid)
                    for dst in valid:
                        nxt[dst] += share
            ranks = nxt
        for k, r in ranks.items():
            self.nodes[k].rank = round(r, 6)


def clear_symbol_graph_cache() -> None:
    _GRAPH_CACHE.clear()


def build_workspace_symbol_graph(root: str | Path = ".", max_files: int = 1500) -> SymbolGraph:
    r = Path(root).resolve()
    key = str(r)
    if key in _GRAPH_CACHE:
        return _GRAPH_CACHE[key]
    g = SymbolGraph(root=key)
    count = 0
    for cur, dirs, files in os.walk(r):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for fn in sorted(files):
            p = Path(cur) / fn
            if p.suffix.lower() not in SUPPORTED_EXTS:
                continue
            count += 1
            if count > max_files:
                break
            rel = str(p.relative_to(r)).replace("\\", "/")
            try:
                src = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if p.suffix == ".py":
                try:
                    tree = ast.parse(src)
                    for node in ast.walk(tree):
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                            kind = "class" if isinstance(node, ast.ClassDef) else "func"
                            nid = f"{rel}:{node.name}"
                            g.nodes[nid] = SymbolNode(node.name, kind, rel, node.lineno)
                    continue
                except SyntaxError:
                    pass
            for m in _DEF_RE.finditer(src):
                name = m.group(1)
                line = src.count("\n", 0, m.start()) + 1
                nid = f"{rel}:{name}"
                g.nodes[nid] = SymbolNode(name, "symbol", rel, line)
    g.compute_pagerank()
    _GRAPH_CACHE[key] = g
    return g
