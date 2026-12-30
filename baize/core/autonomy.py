"""Autonomy policy, Plan Mode, and authoritative named Mode bundles."""
from __future__ import annotations

from dataclasses import dataclass
from .config import load_config

VALID_LEVELS = ("supervised", "balanced", "autonomous")
VALID_MODES = ("coding", "eval", "autonomous", "safe-review")
MODES: dict[str, dict] = {
    "coding": {"autonomy": "balanced", "plan_mode": False, "loop": "default"},
    "eval": {"autonomy": "supervised", "plan_mode": False, "loop": "programmatic"},
    "autonomous": {"autonomy": "autonomous", "plan_mode": False, "loop": "default"},
    "safe-review": {"autonomy": "supervised", "plan_mode": True, "loop": "default"},
}
READONLY_TOOLS = frozenset({
    "read_file", "list_dir", "search_skills", "load_skill", "memory_recall",
    "lsp_definition", "lsp_references", "lsp_hover", "verify_ui",
})


@dataclass
class AutonomyPolicy:
    level: str = "balanced"
    plan_mode: bool = False
    cost_cap: int = 200_000
    tokens_used: int = 0
    downgraded: bool = False

    def __post_init__(self) -> None:
        if self.level not in VALID_LEVELS:
            raise ValueError(f"Invalid autonomy level {self.level!r}; expected {VALID_LEVELS}")

    def record_tokens(self, tokens: int) -> None:
        self.tokens_used += max(0, int(tokens))
        if self.cost_cap > 0 and self.tokens_used > self.cost_cap and self.level != "supervised":
            self.level = "supervised"
            self.downgraded = True

    def allow(self, tool_name: str, args: dict | None = None) -> tuple[bool, str]:
        if self.plan_mode and tool_name not in READONLY_TOOLS:
            return False, f"plan_mode blocks non-readonly tool '{tool_name}'"
        if self.level == "supervised" and tool_name not in READONLY_TOOLS:
            return False, f"supervised autonomy blocks '{tool_name}'"
        if self.level == "balanced" and tool_name == "bash":
            cmd = str((args or {}).get("command", "")).lower()
            for pat in ("rm -rf", "mkfs", "dd if=", ":(){", "shutdown", "reboot"):
                if pat in cmd:
                    return False, f"balanced autonomy blocks destructive command ({pat})"
        return True, ""


def resolve_autonomy_level(cfg: dict | None = None) -> str:
    cfg = cfg or load_config()
    lvl = str(cfg.get("BAIZE_AUTONOMY", "balanced")).strip().lower()
    return lvl if lvl in VALID_LEVELS else "balanced"


def resolve_mode(cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    mode = str(cfg.get("BAIZE_MODE", "")).strip().lower()
    if mode in MODES:
        return dict(MODES[mode])
    return {
        "autonomy": resolve_autonomy_level(cfg),
        "plan_mode": str(cfg.get("BAIZE_PLAN_MODE", "0")).lower() in ("1", "true"),
        "loop": "default",
    }


def build_policy(cfg: dict | None = None) -> AutonomyPolicy:
    cfg = cfg or load_config()
    m = resolve_mode(cfg)
    return AutonomyPolicy(
        level=m["autonomy"],
        plan_mode=bool(m["plan_mode"]),
        cost_cap=int(cfg.get("BAIZE_AUTONOMY_COST_CAP", 200_000) or 200_000),
    )
