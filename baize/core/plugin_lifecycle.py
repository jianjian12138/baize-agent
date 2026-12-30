"""Hot-reload plugin lifecycle manager with user/project/builtin scopes."""
from __future__ import annotations

import importlib.util
import sys
from enum import Enum
from pathlib import Path
from typing import Any

from .config import load_config


class PluginScope(str, Enum):
    BUILTIN = "builtin"
    USER = "user"
    PROJECT = "project"


class HotReloadPluginManager:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self._loaded: dict[str, tuple[Path, PluginScope, Any]] = {}

    def load_plugin(self, path: str | Path, scope: PluginScope = PluginScope.PROJECT) -> str:
        p = Path(path).resolve()
        name = p.stem
        mod_name = f"baize_hot_{name}"
        spec = importlib.util.spec_from_file_location(mod_name, p)
        if not spec or not spec.loader:
            raise ImportError(f"Cannot load plugin {p}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
        self._loaded[name] = (p, scope, mod)
        return name

    def reload_plugin(self, name: str) -> bool:
        if name not in self._loaded:
            return False
        p, scope, _ = self._loaded[name]
        self.load_plugin(p, scope=scope)
        return True

    def unload_plugin(self, name: str) -> bool:
        if name not in self._loaded:
            return False
        self._loaded.pop(name, None)
        sys.modules.pop(f"baize_hot_{name}", None)
        return True

    def list_plugins(self) -> list[dict[str, str]]:
        return [{"name": n, "path": str(p), "scope": s.value} for n, (p, s, _) in sorted(self._loaded.items())]


_PM: HotReloadPluginManager | None = None
def get_plugin_manager(cfg: dict | None = None) -> HotReloadPluginManager:
    global _PM
    if _PM is None or cfg is not None:
        _PM = HotReloadPluginManager(cfg)
    return _PM
