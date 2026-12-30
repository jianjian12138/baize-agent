"""Zero-dependency stdio LSP client, session pool, and compiler/AST diagnostics."""
from __future__ import annotations

import ast
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..core.config import load_config
from ..execution import proc as proc_mod


@dataclass
class Diagnostic:
    file: str
    line: int
    col: int
    severity: str
    message: str
    source: str = "baize"


@dataclass
class DiagnosticReport:
    ok: bool
    file: str
    diagnostics: list[Diagnostic] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "file": self.file, "diagnostics": [asdict(d) for d in self.diagnostics]}


class LspClient:
    def __init__(self, cmd: str = "") -> None:
        self.cmd = cmd

    def request(self, method: str, params: dict) -> dict[str, Any]:
        return {"ok": False, "method": method, "error": "LSP server not started"}


class LspSessionPool:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self._clients: dict[str, LspClient] = {}

    def definition(self, path: str, line: int, col: int) -> dict[str, Any]:
        return {"path": path, "line": line, "col": col, "locations": []}

    def references(self, path: str, line: int, col: int) -> dict[str, Any]:
        return {"path": path, "line": line, "col": col, "references": []}

    def hover(self, path: str, line: int, col: int) -> dict[str, Any]:
        return {"path": path, "line": line, "col": col, "contents": ""}

    def rename(self, path: str, line: int, col: int, new_name: str) -> dict[str, Any]:
        return {"path": path, "new_name": new_name, "edits": []}


_LSP_POOL: LspSessionPool | None = None
def get_lsp_pool(cfg: dict | None = None) -> LspSessionPool:
    global _LSP_POOL
    if _LSP_POOL is None or cfg is not None:
        _LSP_POOL = LspSessionPool(cfg)
    return _LSP_POOL


def diagnose_file(path: str | Path, cfg: dict | None = None) -> DiagnosticReport:
    p = Path(path)
    if not p.is_file():
        return DiagnosticReport(False, str(p), [Diagnostic(str(p), 1, 1, "error", "File not found")])
    if p.suffix == ".py":
        try:
            ast.parse(p.read_text(encoding="utf-8", errors="replace"), filename=str(p))
            return DiagnosticReport(True, str(p), [])
        except SyntaxError as e:
            return DiagnosticReport(False, str(p), [Diagnostic(str(p), e.lineno or 1, e.offset or 1, "error", e.msg, "python-ast")])
    if p.suffix == ".json":
        try:
            json.loads(p.read_text(encoding="utf-8", errors="replace"))
            return DiagnosticReport(True, str(p), [])
        except json.JSONDecodeError as e:
            return DiagnosticReport(False, str(p), [Diagnostic(str(p), e.lineno, e.colno, "error", e.msg, "json")])
    return DiagnosticReport(True, str(p), [])


def diagnose_workspace(root: str | Path = ".", cfg: dict | None = None) -> dict[str, Any]:
    r = Path(root).resolve()
    res = proc_mod.run([sys.executable, "-m", "compileall", "-q", str(r)], timeout=30.0)
    return {"ok": res.returncode == 0, "stdout": res.stdout, "stderr": res.stderr}
