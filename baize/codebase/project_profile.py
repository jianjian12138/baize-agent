"""Polyglot project fingerprint detection & automated build/test/lint gate."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..execution import proc as proc_mod

_PROFILE_CACHE: dict[str, "ProjectProfile"] = {}


@dataclass
class ProjectProfile:
    root: str
    languages: list[str] = field(default_factory=list)
    test_cmd: str = ""
    lint_cmd: str = ""
    build_cmd: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def clear_profile_cache() -> None:
    _PROFILE_CACHE.clear()


def detect_project_profile(root: str | Path = ".") -> ProjectProfile:
    r = Path(root).resolve()
    if str(r) in _PROFILE_CACHE:
        return _PROFILE_CACHE[str(r)]
    langs, test_cmd, lint_cmd, build_cmd = [], "", "", ""
    if (r / "pyproject.toml").exists() or (r / "setup.py").exists():
        langs.append("python")
        test_cmd = "python -m pytest -q"
    if (r / "package.json").exists():
        langs.append("node")
        test_cmd = test_cmd or "npm test"
    if (r / "Cargo.toml").exists():
        langs.append("rust")
        test_cmd, build_cmd = test_cmd or "cargo test", "cargo build"
    if (r / "go.mod").exists():
        langs.append("go")
        test_cmd, build_cmd = test_cmd or "go test ./...", "go build ./..."
    prof = ProjectProfile(str(r), langs or ["unknown"], test_cmd, lint_cmd, build_cmd)
    _PROFILE_CACHE[str(r)] = prof
    return prof


def run_polyglot_gate(root: str | Path = ".") -> dict[str, Any]:
    prof = detect_project_profile(root)
    if not prof.test_cmd:
        return {"ok": True, "skipped": True, "profile": prof.to_dict()}
    res = proc_mod.run(prof.test_cmd, cwd=root, shell=True, timeout=120.0)
    return {"ok": res.returncode == 0, "returncode": res.returncode, "stdout": res.stdout[-2000:], "profile": prof.to_dict()}
