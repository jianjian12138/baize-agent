"""Runtime, configuration, and sandbox posture diagnostics (`baize doctor`)."""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import __version__
from ..core.config import ConfigError, ROOT, load_config, validate
from ..execution.sandbox import sandbox_posture


@dataclass
class DoctorReport:
    passed: bool
    checks: list[dict[str, Any]] = field(default_factory=list)
    version: str = __version__


def run_checks(fix: bool = False, cfg: dict | None = None) -> DoctorReport:
    cfg = cfg or load_config()
    checks: list[dict[str, Any]] = []
    ok = True
    checks.append({"name": "python", "ok": sys.version_info >= (3, 10), "detail": sys.version.split()[0]})
    try:
        validate(cfg)
        checks.append({"name": "config", "ok": True, "detail": "valid"})
    except ConfigError as e:
        ok = False
        checks.append({"name": "config", "ok": False, "detail": str(e)})
    pdir = Path(cfg["BAIZE_PERSISTENCE_DIR"])
    if fix:
        pdir.mkdir(parents=True, exist_ok=True)
    checks.append({"name": "persistence_dir", "ok": pdir.exists(), "detail": str(pdir)})
    sp = sandbox_posture(cfg)
    checks.append({"name": "sandbox", "ok": True, "detail": f"{sp['configured_mode']} ({sp['effective_isolation']})"})
    return DoctorReport(ok, checks)


def format_report(rep: DoctorReport) -> str:
    lines = [f"Baize Doctor v{rep.version} — {'PASS' if rep.passed else 'FAIL'}"]
    for c in rep.checks:
        lines.append(f"  [{'OK' if c['ok'] else 'FAIL'}] {c['name']}: {c['detail']}")
    return "\n".join(lines)
