"""Parallel Git worktree pool for isolated multi-agent speculation."""
from __future__ import annotations

import shutil
from pathlib import Path
from . import proc as proc_mod


class WorktreePool:
    def __init__(self, repo: str | Path, base_dir: str | Path | None = None) -> None:
        self.repo = Path(repo).resolve()
        self.base_dir = Path(base_dir) if base_dir else self.repo / ".baize_worktrees"

    def acquire(self, name: str, ref: str = "HEAD") -> Path:
        wt = self.base_dir / name
        if wt.exists():
            return wt
        wt.parent.mkdir(parents=True, exist_ok=True)
        res = proc_mod.run(["git", "-C", str(self.repo), "worktree", "add", "--detach", str(wt), ref], timeout=30.0)
        if res.returncode != 0:
            raise RuntimeError(f"git worktree add failed: {res.stderr}")
        return wt

    def release(self, name: str) -> None:
        wt = self.base_dir / name
        if wt.exists():
            proc_mod.run(["git", "-C", str(self.repo), "worktree", "remove", "--force", str(wt)], timeout=15.0)
            shutil.rmtree(wt, ignore_errors=True)
