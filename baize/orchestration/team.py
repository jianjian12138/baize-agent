"""Team roles, multi-agent config, and scoped subagent isolation."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.agent import Agent
from ..core.config import load_config
from ..execution.tools import ToolRegistry, default_registry


@dataclass
class Role:
    name: str
    description: str = ""
    tools: list[str] = field(default_factory=list)


@dataclass
class TeamConfig:
    roles: dict[str, Role] = field(default_factory=dict)


def load_roles(cfg: dict | None = None) -> dict[str, Role]:
    return {
        "director": Role("director", "Plans and decomposes goals", ["read_file", "list_dir", "grep_search"]),
        "executor": Role("executor", "Implements changes and runs tests", []),
        "verifier": Role("verifier", "Independently verifies evidence", ["read_file", "list_dir", "bash", "diagnostics"]),
    }


def build_team(cfg: dict | None = None) -> TeamConfig:
    return TeamConfig(roles=load_roles(cfg))


@dataclass
class SubagentDef:
    name: str
    description: str = ""
    tools: list[str] = field(default_factory=list)
    disallowed_tools: list[str] = field(default_factory=list)
    model: str = ""
    permission_mode: str = "default"
    skills: list[str] = field(default_factory=list)
    instructions: str = ""
    prompt: str = ""

    def effective_tools(self, cfg: dict | None = None) -> list[str]:
        base = list(self.tools) if self.tools else default_registry(cfg).names()
        dis = set(self.disallowed_tools)
        return [t for t in base if t not in dis]

    def registry(self, cfg: dict | None = None) -> ToolRegistry:
        return build_scoped_registry(self.effective_tools(cfg), disallowed=self.disallowed_tools, cfg=cfg)

    def build_agent(self, cfg: dict | None = None, client: Any = None) -> Agent:
        return Agent(role=self.name, cfg=cfg, client=client, registry=self.registry(cfg))

    def run(self, goal: str, cfg: dict | None = None, client: Any = None) -> str:
        res = self.build_agent(cfg=cfg, client=client).run(goal, extra_system=self.instructions or self.prompt)
        return res.final_text


def _split_list(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    return [x.strip() for x in str(val).split(",") if x.strip()]


def load_subagent(path: str | Path) -> SubagentDef:
    p = Path(path)
    txt = p.read_text(encoding="utf-8", errors="replace")
    if p.suffix == ".json":
        d = json.loads(txt)
        return SubagentDef(
            name=d.get("name", p.stem), description=d.get("description", ""),
            tools=_split_list(d.get("tools", [])), disallowed_tools=_split_list(d.get("disallowed_tools", d.get("disallowedTools", []))),
            model=d.get("model", ""), instructions=d.get("instructions", ""), prompt=d.get("instructions", ""),
        )
    meta: dict[str, Any] = {"name": p.stem}
    body = txt
    if txt.startswith("---"):
        parts = txt.split("---", 2)
        if len(parts) == 3:
            fm, body = parts[1], parts[2].strip()
            cur_k = None
            for line in fm.splitlines():
                s = line.strip()
                if s.startswith("- ") and cur_k:
                    meta.setdefault(cur_k, []).append(s[2:].strip())
                elif ":" in s:
                    k, _, v = s.partition(":")
                    k, v = k.strip(), v.strip()
                    if v:
                        meta[k] = v
                        cur_k = None
                    else:
                        meta[k] = []
                        cur_k = k
    return SubagentDef(
        name=meta.get("name", p.stem), description=meta.get("description", ""),
        tools=_split_list(meta.get("tools", [])),
        disallowed_tools=_split_list(meta.get("disallowed_tools", meta.get("disallowedTools", []))),
        model=meta.get("model", ""), permission_mode=meta.get("permission_mode", "default"),
        skills=_split_list(meta.get("skills", [])), instructions=body, prompt=body,
    )


def build_scoped_registry(allowed: list[str] | None = None, disallowed: list[str] | None = None,
                          cfg: dict | None = None) -> ToolRegistry:
    full = default_registry(cfg)
    dis = set(disallowed or [])
    names = allowed if allowed is not None else full.names()
    scoped = ToolRegistry()
    for n in names:
        if n not in dis and (t := full.get(n)) is not None:
            scoped.register(t.name, t.description, t.parameters, t.fn)
    return scoped
