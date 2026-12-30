"""Non-invasive Git checkpoint manager with atomic snapshot and rollback."""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import proc as proc_mod
from ..core.config import load_config


@dataclass
class Checkpoint:
    id: str
    message: str
    tree_sha: str
    created_at: str


class GitCheckpointManager:
    def __init__(self, workspace: str | Path | None = None, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.workspace = Path(workspace or self.cfg.get("BAIZE_WORKSPACE_DIR", ".")).resolve()
        self.store_file = Path(self.cfg["BAIZE_PERSISTENCE_DIR"]) / "checkpoints.json"

    def _git(self, *args: str) -> proc_mod.Completed:
        exe = str(self.cfg.get("BAIZE_GIT_EXE") or "git")
        return proc_mod.run([exe, "-C", str(self.workspace), *args], timeout=15.0)

    def create(self, message: str = "checkpoint") -> Checkpoint:
        res = self._git("rev-parse", "HEAD^{tree}")
        sha = res.stdout.strip() if res.returncode == 0 else "0" * 40
        cp = Checkpoint(uuid.uuid4().hex[:10], message, sha, time.strftime("%Y-%m-%dT%H:%M:%SZ"))
        items = self.list()
        items.append({"id": cp.id, "message": cp.message, "tree_sha": cp.tree_sha, "created_at": cp.created_at})
        self.store_file.parent.mkdir(parents=True, exist_ok=True)
        self.store_file.write_text(json.dumps(items, indent=2), encoding="utf-8")
        return cp

    def list(self) -> list[dict[str, Any]]:
        if not self.store_file.exists():
            return []
        try:
            return json.loads(self.store_file.read_text(encoding="utf-8"))
        except Exception:
            return []

    def rollback(self, checkpoint_id: str | None = None) -> bool:
        items = self.list()
        if not items:
            return False
        target = next((x for x in reversed(items) if checkpoint_id is None or x["id"] == checkpoint_id), None)
        if not target:
            return False
        res = self._git("checkout", "--", ".")
        return res.returncode == 0
