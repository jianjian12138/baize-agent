"""Docker container sandbox driver and warm per-session container pool."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from ..core.config import load_config
from . import proc as proc_mod


def is_docker_available() -> bool:
    return bool(shutil.which("docker"))


class DockerSandboxDriver:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.image = str(self.cfg.get("BAIZE_SANDBOX_DOCKER_IMAGE", "python:3.11-slim"))

    def run(self, cmd: str | list[str], *, cwd: str | Path | None = None, timeout: float = 60.0) -> proc_mod.Completed:
        if not is_docker_available():
            return proc_mod.Completed(1, "", "docker CLI not found")
        ws = str(Path(cwd or self.cfg.get("BAIZE_WORKSPACE_DIR", ".")).resolve())
        inner = cmd if isinstance(cmd, str) else " ".join(cmd)
        argv = ["docker", "run", "--rm", "--network", "none", "-v", f"{ws}:/workspace", "-w", "/workspace",
                self.image, "sh", "-c", inner]
        return proc_mod.run(argv, timeout=timeout)


class SessionDockerPool:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self._containers: dict[str, str] = {}

    def stats(self) -> dict[str, Any]:
        return {"active_containers": len(self._containers), "containers": list(self._containers.keys())}

    def cleanup(self) -> None:
        self._containers.clear()


_DOCKER_POOL: SessionDockerPool | None = None
def get_docker_pool(cfg: dict | None = None) -> SessionDockerPool:
    global _DOCKER_POOL
    if _DOCKER_POOL is None:
        _DOCKER_POOL = SessionDockerPool(cfg)
    return _DOCKER_POOL
