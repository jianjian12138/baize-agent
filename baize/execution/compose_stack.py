"""Docker Compose test stack orchestrator."""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.config import load_config
from . import proc as proc_mod


@dataclass
class ComposeStackInfo:
    file: str
    running: bool
    services: list[str]


def detect_compose_cmd() -> list[str] | None:
    if shutil.which("docker"):
        return ["docker", "compose"]
    if shutil.which("docker-compose"):
        return ["docker-compose"]
    return None


def discover_compose_file(root: str | Path) -> Path | None:
    p = Path(root)
    for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
        if (p / name).is_file():
            return p / name
    return None


class ComposeStackManager:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()

    def up(self, file_path: str | Path | None = None) -> dict[str, Any]:
        cmd = detect_compose_cmd()
        if not cmd:
            return {"ok": False, "error": "docker compose not available"}
        f = Path(file_path) if file_path else discover_compose_file(self.cfg.get("BAIZE_WORKSPACE_DIR", "."))
        if not f:
            return {"ok": False, "error": "no compose file found"}
        res = proc_mod.run([*cmd, "-f", str(f), "up", "-d"], timeout=float(self.cfg.get("BAIZE_COMPOSE_TIMEOUT", 60)))
        return {"ok": res.returncode == 0, "stdout": res.stdout, "stderr": res.stderr}

    def down(self, file_path: str | Path | None = None) -> dict[str, Any]:
        cmd = detect_compose_cmd()
        if not cmd:
            return {"ok": False, "error": "docker compose not available"}
        f = Path(file_path) if file_path else discover_compose_file(self.cfg.get("BAIZE_WORKSPACE_DIR", "."))
        if not f:
            return {"ok": False, "error": "no compose file found"}
        res = proc_mod.run([*cmd, "-f", str(f), "down"], timeout=30.0)
        return {"ok": res.returncode == 0, "stdout": res.stdout, "stderr": res.stderr}


_COMPOSE_MGR: ComposeStackManager | None = None
def get_compose_manager(cfg: dict | None = None) -> ComposeStackManager:
    global _COMPOSE_MGR
    if _COMPOSE_MGR is None or cfg is not None:
        _COMPOSE_MGR = ComposeStackManager(cfg)
    return _COMPOSE_MGR
