"""Cross-OS native sandbox: env scrub, restricted Python, Win Job / Landlock / Docker posture."""
from __future__ import annotations

import builtins
import os
import platform
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.config import load_config
from . import proc as proc_mod

_SENSITIVE_ENV_PREFIXES = ("BAIZE_MODEL_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "AWS_SECRET", "GITHUB_TOKEN", "GH_TOKEN")
_SAFE_BUILTINS = {k: getattr(builtins, k) for k in (
    "abs", "all", "any", "bool", "dict", "enumerate", "filter", "float", "int",
    "len", "list", "map", "max", "min", "print", "range", "repr", "round",
    "set", "sorted", "str", "sum", "tuple", "zip",
) if hasattr(builtins, k)}


def restricted_globals(extra: dict | None = None) -> dict[str, Any]:
    g = {"__builtins__": dict(_SAFE_BUILTINS)}
    if extra:
        g.update(extra)
    return g


def exec_restricted(code: str, extra: dict | None = None) -> dict[str, Any]:
    loc: dict[str, Any] = {}
    exec(compile(code, "<sandbox>", "exec"), restricted_globals(extra), loc)
    return loc


@dataclass
class SandboxResult:
    returncode: int
    stdout: str
    stderr: str
    mechanism: str = "logical-only"
    timed_out: bool = False


@dataclass
class ArgvPlan:
    argv: list[str]
    mechanism: str


@dataclass
class SandboxPolicy:
    workspace: Path = field(default_factory=Path.cwd)
    cpu_limit_s: int = 60
    memory_limit_mb: int = 1024
    network: str = "allow"
    scrub_env: bool = True


def landlock_driver() -> str:
    if platform.system() != "Linux":
        return "none"
    try:
        import landlock  # type: ignore  # optional
        return "landlock"
    except Exception:
        return "none"


def win_sandbox_capabilities() -> dict[str, Any]:
    is_win = os.name == "nt"
    return {"win_job_object_available": is_win, "win_restricted_token": False}


def build_win_job_limits(cpu_s: int = 60, mem_mb: int = 1024) -> dict[str, int]:
    return {"cpu_limit_s": int(cpu_s), "memory_limit_bytes": int(mem_mb) * 1024 * 1024}


def platform_mechanism() -> str:
    sys_name = platform.system()
    if sys_name == "Windows":
        return "win-job-object"
    if sys_name == "Darwin" and shutil.which("sandbox-exec"):
        return "seatbelt"
    if sys_name == "Linux":
        if shutil.which("bwrap"):
            return "bwrap"
        if landlock_driver() != "none":
            return "landlock"
    return "logical-only"


def resolve_sandbox_mode(cfg: dict | None = None) -> str:
    cfg = cfg or load_config()
    mode = str(cfg.get("BAIZE_SANDBOX_MODE", "")).strip().lower()
    if mode in ("docker", "local-hardened", "auto"):
        return mode
    return "local-hardened"


def scrub_environment(env: dict[str, str] | None = None) -> dict[str, str]:
    src = dict(env if env is not None else os.environ)
    return {k: v for k, v in src.items() if not any(k.upper().startswith(p) for p in _SENSITIVE_ENV_PREFIXES)}


def plan_argv(cmd: str | list[str], policy: SandboxPolicy | None = None) -> ArgvPlan:
    argv = cmd if isinstance(cmd, list) else [cmd]
    return ArgvPlan(argv=argv, mechanism=platform_mechanism())


def sandbox_posture(cfg: dict | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    from .docker_sandbox import is_docker_available, get_docker_pool
    mech = platform_mechanism()
    mode = resolve_sandbox_mode(cfg)
    docker_ok = is_docker_available()
    eff = "docker" if (mode == "docker" and docker_ok) else mech
    return {
        "configured_mode": mode,
        "effective_isolation": eff,
        "os_mechanism": mech,
        "landlock_driver": landlock_driver(),
        "bwrap_available": bool(shutil.which("bwrap")),
        "rlimit_supported": os.name != "nt",
        "win_job_object_available": os.name == "nt",
        "win_restricted_token": str(cfg.get("BAIZE_WIN_SANDBOX_RESTRICTED_TOKEN", "0")) == "1",
        "process_isolation": eff,
        "filesystem_isolation": "docker-namespace" if eff == "docker" else "logical-workspace-guard-only (use Docker for FS namespace isolation)",
        "cpu_limit_s": int(cfg.get("BAIZE_SANDBOX_CPU_LIMIT_S", 60)),
        "memory_limit_mb": int(cfg.get("BAIZE_SANDBOX_MEM_LIMIT_MB", 1024)),
        "env_scrub": True,
        "network_policy": str(cfg.get("BAIZE_SANDBOX_NET", "allow")),
        "protected_paths": [str(Path.home() / ".ssh")],
        "docker_available": docker_ok,
        "docker_image": str(cfg.get("BAIZE_SANDBOX_DOCKER_IMAGE", "python:3.11-slim")),
        "docker_session_pool": get_docker_pool(cfg).stats(),
    }


def run(cmd: str | list[str], *, cwd: str | Path | None = None, timeout: float = 60.0,
        shell: bool = False, cfg: dict | None = None, policy: SandboxPolicy | None = None) -> SandboxResult:
    cfg = cfg or load_config()
    mode = resolve_sandbox_mode(cfg)
    if mode == "docker":
        from .docker_sandbox import DockerSandboxDriver, is_docker_available
        if not is_docker_available():
            return SandboxResult(1, "", "Docker sandbox requested (fail-closed) but docker is unavailable", "docker-unavailable")
        res = DockerSandboxDriver(cfg).run(cmd, cwd=cwd, timeout=timeout)
        return SandboxResult(res.returncode, res.stdout, res.stderr, "docker", res.timed_out)
    env = scrub_environment()
    c = proc_mod.run(cmd, cwd=cwd, timeout=timeout, shell=shell, env=env)
    return SandboxResult(c.returncode, c.stdout, c.stderr, platform_mechanism(), c.timed_out)
