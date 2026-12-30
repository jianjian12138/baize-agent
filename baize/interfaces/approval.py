"""Interactive diff approval policy and SQLite WAL ApprovalQueue (zero-leak)."""
from __future__ import annotations

import difflib
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.config import load_config
from ..core.runtime_ctx import open_sqlite
from .ui import supports_color


def render_unified_diff(old: str, new: str, path: str = "file") -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), fromfile=f"a/{path}", tofile=f"b/{path}"))


def build_tool_preview(tool_name: str, args: dict[str, Any]) -> str:
    return f"Tool: {tool_name}\nArgs: {json.dumps(args, ensure_ascii=False, indent=2)[:500]}"


@dataclass
class ApprovalRequest:
    id: str
    tool: str
    args: dict[str, Any]
    status: str = "pending"
    created_at: float = field(default_factory=time.time)


@dataclass
class ApprovalDecision:
    approved: bool
    reason: str = ""


class TieredApprovalPolicy:
    def __init__(self, mode: str = "tiered") -> None:
        self.mode = mode

    def needs_approval(self, tool_name: str) -> bool:
        if self.mode == "auto":
            return False
        if self.mode == "strict":
            return True
        return tool_name in ("bash", "write_file", "patch_file", "git")


def make_terminal_approval_callback():
    def _cb(tool_name: str, args: dict[str, Any]) -> bool:
        print(build_tool_preview(tool_name, args))
        ans = input(f"Approve {tool_name}? [y/N]: ").strip().lower()
        return ans in ("y", "yes")
    return _cb


def format_status_bar(session_id: str, steps: int = 0, tokens: int = 0) -> str:
    return f"session={session_id} steps={steps} tokens={tokens}"


class ApprovalQueue:
    def __init__(self, db_path: str | Path | None = None, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.db_path = Path(db_path) if db_path else Path(self.cfg["BAIZE_PERSISTENCE_DIR"]) / "approvals.sqlite3"
        with open_sqlite(self.db_path) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS approvals (id TEXT PRIMARY KEY, tool TEXT, args TEXT, status TEXT, ts REAL)")

    def submit(self, tool: str, args: dict[str, Any]) -> str:
        aid = uuid.uuid4().hex[:10]
        with open_sqlite(self.db_path) as conn:
            conn.execute("INSERT INTO approvals VALUES (?, ?, ?, 'pending', ?)", (aid, tool, json.dumps(args), time.time()))
        return aid

    def resolve(self, aid: str, approved: bool) -> bool:
        st = "approved" if approved else "denied"
        with open_sqlite(self.db_path) as conn:
            cur = conn.execute("UPDATE approvals SET status=? WHERE id=?", (st, aid))
            return cur.rowcount > 0

    def list(self, status: str | None = None) -> list[dict[str, Any]]:
        with open_sqlite(self.db_path) as conn:
            sql = "SELECT id, tool, args, status, ts FROM approvals" + (" WHERE status=?" if status else "")
            rows = conn.execute(sql, (status,) if status else ()).fetchall()
        return [{"id": r[0], "tool": r[1], "args": json.loads(r[2]), "status": r[3], "ts": r[4]} for r in rows]


_AQ: ApprovalQueue | None = None
def get_approval_queue(cfg: dict | None = None) -> ApprovalQueue:
    global _AQ
    if _AQ is None or cfg is not None:
        _AQ = ApprovalQueue(cfg=cfg)
    return _AQ
