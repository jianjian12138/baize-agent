"""Plugin registry and hot-reload lifecycle manager."""
from __future__ import annotations

import importlib.util
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from .config import load_config


@dataclass
class Plugin:
    name: str
    hooks: dict[str, Callable] = field(default_factory=dict)


class PluginRegistry:
    def __init__(self) -> None:
        self._plugins: dict[str, Plugin] = {}

    def discover(self, cfg: dict | None = None) -> list[str]:
        cfg = cfg or load_config()
        if str(cfg.get("BAIZE_PLUGINS_ENABLED", "1")).lower() not in ("1", "true"):
            return []
        d = str(cfg.get("BAIZE_PLUGINS_DIR", "")).strip()
        if not d or not Path(d).is_dir():
            return list(self._plugins.keys())
        for p in sorted(Path(d).glob("*.py")):
            if p.stem not in self._plugins:
                spec = importlib.util.spec_from_file_location(f"baize_plugin_{p.stem}", p)
                if spec and spec.loader:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    hooks = getattr(mod, "HOOKS", {})
                    self._plugins[p.stem] = Plugin(p.stem, dict(hooks))
        return list(self._plugins.keys())

    def fire(self, event: str, payload: dict | None = None) -> list[Any]:
        out = []
        for pl in self._plugins.values():
            fn = pl.hooks.get(event)
            if callable(fn):
                out.append(fn(payload or {}))
        return out


registry = PluginRegistry()
