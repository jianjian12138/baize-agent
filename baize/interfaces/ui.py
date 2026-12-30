"""Terminal UI, ANSI palette, progress spinner, session renderer, and setup wizard."""
from __future__ import annotations

import difflib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.config import ENV_FILE, load_config


def supports_color(cfg: dict | None = None) -> bool:
    if str((cfg or {}).get("BAIZE_FORCE_COLOR", os.environ.get("BAIZE_FORCE_COLOR", "0"))) == "1":
        return True
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


class Palette:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
    def wrap(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.enabled else text
    def green(self, t: str) -> str: return self.wrap("32", t)
    def red(self, t: str) -> str: return self.wrap("31", t)
    def yellow(self, t: str) -> str: return self.wrap("33", t)
    def cyan(self, t: str) -> str: return self.wrap("36", t)
    def dim(self, t: str) -> str: return self.wrap("2", t)


class ProgressUI:
    def __init__(self, stream=None) -> None:
        self.stream = stream or sys.stderr

    def render(self, event: str, data: dict | None = None) -> None:
        self.stream.write(f"[{event}] {json.dumps(data or {}, ensure_ascii=False)}\n")
        self.stream.flush()


def render_fork_tree(tree: dict[str, list[str]]) -> str:
    return "\n".join(f"{k} -> {v}" for k, v in sorted(tree.items())) or "(empty)"


def render_compress_report(rep: dict[str, Any]) -> str:
    return f"Session {rep.get('session_id')}: {rep.get('before_tokens',0)} -> {rep.get('after_tokens',0)} tokens"


def render(text: str) -> str:
    return text


def find_session_file(session_id: str, cfg: dict | None = None) -> Path | None:
    d = Path((cfg or load_config())["BAIZE_SESSIONS_DIR"])
    p = d / f"{session_id}.jsonl"
    return p if p.exists() else None


def render_session(session_id: str, cfg: dict | None = None) -> str:
    p = find_session_file(session_id, cfg)
    if not p:
        return f"Session {session_id} not found"
    lines = []
    for raw in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            r = json.loads(raw)
            if r.get("kind") == "message":
                m = r["message"]
                lines.append(f"[{m.get('role')}] {str(m.get('content',''))[:300]}")
        except Exception:
            continue
    return "\n".join(lines)


@dataclass
class ProviderPreset:
    name: str
    base_url: str
    default_model: str


def update_env_file(updates: dict[str, str], env_path: Path = ENV_FILE) -> Path:
    existing = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    seen = set()
    out = []
    for line in existing:
        if "=" in line and not line.strip().startswith("#"):
            k = line.split("=", 1)[0].strip()
            if k in updates:
                out.append(f"{k}={updates[k]}")
                seen.add(k)
                continue
        out.append(line)
    for k, v in updates.items():
        if k not in seen:
            out.append(f"{k}={v}")
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return env_path


def run_setup_wizard(cfg: dict | None = None) -> dict[str, str]:
    base = input("BAIZE_MODEL_BASE_URL [https://api.openai.com/v1]: ").strip() or "https://api.openai.com/v1"
    model = input("BAIZE_MODEL_NAME [gpt-4o-mini]: ").strip() or "gpt-4o-mini"
    key = input("BAIZE_MODEL_API_KEY: ").strip()
    updates = {"BAIZE_MODEL_BASE_URL": base, "BAIZE_MODEL_NAME": model, "BAIZE_MODEL_API_KEY": key}
    update_env_file(updates)
    return updates
