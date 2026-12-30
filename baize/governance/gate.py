"""NO FAKE DONE physical gates: manifest validation, coverage staleness, composition, quality."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.config import ROOT, load_config


@dataclass
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate_manifest(path: str | Path) -> ValidationResult:
    p = Path(path)
    if not p.is_file():
        return ValidationResult(False, [f"Manifest not found: {p}"])
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return ValidationResult(False, [f"Invalid JSON in {p}: {e}"])
    errors, warnings = [], []
    if not data.get("project"):
        errors.append("missing 'project'")
    if not data.get("version"):
        errors.append("missing 'version'")
    base = p.parent
    for ph in data.get("phases", []):
        if ph.get("status") == "done":
            ev = ph.get("evidence") or []
            if not ev:
                errors.append(f"phase {ph.get('id','?')} marked done without evidence (NO FAKE DONE)")
            else:
                for item in ev:
                    if not (base / str(item)).exists() and not Path(str(item)).exists():
                        errors.append(f"phase {ph.get('id','?')} missing evidence file: {item}")
    return ValidationResult(len(errors) == 0, errors, warnings)


def format_result(res: ValidationResult) -> str:
    status = "PASS" if res.ok else "FAIL"
    lines = [f"MANIFEST GATE: {status}"]
    lines.extend(f"  ERROR: {e}" for e in res.errors)
    lines.extend(f"  WARN: {w}" for w in res.warnings)
    return "\n".join(lines)


def tracked_paths(root: str | Path = ROOT) -> list[Path]:
    return [p for p in (Path(root) / "baize").rglob("*.py") if "__pycache__" not in p.parts]


def newest_source(root: str | Path = ROOT) -> Path | None:
    files = tracked_paths(root)
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def newest_source_mtime(root: str | Path = ROOT) -> float:
    ns = newest_source(root)
    return ns.stat().st_mtime if ns else 0.0


def resolve_coverage_data_file(cfg: dict | None = None) -> Path:
    cfg = cfg or load_config()
    return Path(cfg.get("BAIZE_COVERAGE_DATA", ".coverage"))


def coverage_data_is_stale(cfg: dict | None = None, root: str | Path = ROOT) -> bool:
    cov = resolve_coverage_data_file(cfg)
    return (not cov.exists()) or (cov.stat().st_mtime < newest_source_mtime(root))


def check_manifest(cfg: dict | None = None) -> ValidationResult:
    cfg = cfg or load_config()
    return validate_manifest(cfg.get("BAIZE_MANIFEST", "baize.manifest.json"))


def check_coverage(cfg: dict | None = None) -> ValidationResult:
    cov = resolve_coverage_data_file(cfg)
    if not cov.exists():
        return ValidationResult(False, [f"Coverage file not found: {cov}"])
    return ValidationResult(True)


def check_composition(cfg: dict | None = None) -> ValidationResult:
    from ..core.component import CompositionKernel
    try:
        CompositionKernel(cfg).assemble()
        return ValidationResult(True)
    except Exception as e:
        return ValidationResult(False, [str(e)])


def check_loop_integrity() -> ValidationResult:
    from ..core.agent import Agent
    return ValidationResult(hasattr(Agent, "run"))


def check_quality(score: float = 1.0, cfg: dict | None = None) -> ValidationResult:
    thr = float((cfg or load_config()).get("BAIZE_QUALITY_THRESHOLD", 0.8))
    return ValidationResult(score >= thr, [] if score >= thr else [f"score {score} < {thr}"])


def run_gate(cfg: dict | None = None) -> dict[str, Any]:
    m = check_manifest(cfg)
    c = check_composition(cfg)
    l = check_loop_integrity()
    ok = m.ok and c.ok and l.ok
    return {"ok": ok, "manifest": m.ok, "composition": c.ok, "loop": l.ok, "errors": m.errors + c.errors + l.errors}
