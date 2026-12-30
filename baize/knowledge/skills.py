"""Skill index, search, creation, audit, and Hermes distiller."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..core.config import load_config, skill_library_paths


def safe_name(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "").strip()).strip("-") or "unnamed-skill"


def scan_library(root: str | Path, source: str = "builtin") -> list[dict[str, str]]:
    r = Path(root)
    if not r.is_dir():
        return []
    items = []
    for sf in sorted(r.rglob("SKILL.md")):
        txt = sf.read_text(encoding="utf-8", errors="replace")
        desc = ""
        for line in txt.splitlines():
            s = line.strip()
            if s.lower().startswith("description:"):
                desc = s.split(":", 1)[1].strip().strip('"').strip("'")
                break
        items.append({"name": sf.parent.name, "source": source, "description": desc, "skill_file": str(sf)})
    return items


def build_index(cfg: dict | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    libs = skill_library_paths(cfg)
    entries = scan_library(Path(cfg["BAIZE_ASSETS_DIR"]) / "skills", "builtin")
    entries += scan_library(Path(cfg["BAIZE_USER_SKILLS_DIR"]), "user")
    for lp in libs:
        entries += scan_library(lp, lp.name)
    idx = {"count": len(entries), "libraries": [str(p) for p in libs], "skills": entries}
    out = Path(cfg["BAIZE_INDEX_FILE"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(idx, indent=2, ensure_ascii=False), encoding="utf-8")
    return idx


def load_index(cfg: dict | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    p = Path(cfg["BAIZE_INDEX_FILE"])
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return build_index(cfg)


def search(keyword: str, cfg: dict | None = None) -> list[dict[str, str]]:
    kw = (keyword or "").lower()
    skills = load_index(cfg).get("skills", [])
    return [s for s in skills if not kw or kw in s["name"].lower() or kw in s.get("description", "").lower()]


def create_skill(name: str, content: str, cfg: dict | None = None) -> Path:
    cfg = cfg or load_config()
    sn = safe_name(name)
    p = Path(cfg["BAIZE_USER_SKILLS_DIR"]) / sn / "SKILL.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


def get_skill_content(name: str, cfg: dict | None = None) -> str | None:
    for s in search(name, cfg):
        if s["name"] == name or safe_name(name) == s["name"]:
            p = Path(s["skill_file"])
            if p.exists():
                return p.read_text(encoding="utf-8", errors="replace")
    return None


def get_full_skills_catalog(cfg: dict | None = None) -> list[dict[str, str]]:
    return load_index(cfg).get("skills", [])


def audit_index(cfg: dict | None = None) -> dict[str, Any]:
    skills = load_index(cfg).get("skills", [])
    missing = [s["skill_file"] for s in skills if not Path(s["skill_file"]).exists()]
    return {"total": len(skills), "missing": missing, "ok": len(missing) == 0}


def verify_skill_draft(draft: dict) -> tuple[bool, list[str]]:
    reasons = []
    if not draft.get("name"):
        reasons.append("missing name")
    if not draft.get("steps"):
        reasons.append("missing steps")
    if "dependencies" not in draft:
        reasons.append("missing dependencies declaration")
    return len(reasons) == 0, reasons


def record_usage(name: str, cfg: dict | None = None) -> None:
    cfg = cfg or load_config()
    p = Path(cfg["BAIZE_PERSISTENCE_DIR"]) / "skill_usage.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    data[name] = data.get(name, 0) + 1
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")


def skill_stats(cfg: dict | None = None) -> dict[str, int]:
    cfg = cfg or load_config()
    p = Path(cfg["BAIZE_PERSISTENCE_DIR"]) / "skill_usage.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


class SkillHarvester:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()

    def harvest(self, name: str, steps: list[dict], summary: str = "") -> Path | None:
        draft = {"name": name, "steps": steps, "dependencies": []}
        ok, _ = verify_skill_draft(draft)
        if not ok:
            return None
        body = f"---\nname: {safe_name(name)}\ndescription: {summary or name}\n---\n\n{json.dumps(steps, indent=2)}\n"
        return create_skill(name, body, self.cfg)
