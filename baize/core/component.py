"""Composition kernel: 9 swappable component kinds with Protocol verification."""
from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Protocol, runtime_checkable

from .config import load_config


class ComponentError(Exception):
    pass


class Kind(str, Enum):
    MODEL = "model"
    TOOL = "tool"
    SKILL = "skill"
    SESSION = "session"
    SANDBOX = "sandbox"
    LOOP = "loop"
    SCHEDULER = "scheduler"
    UI = "ui"
    STORAGE = "storage"


@runtime_checkable
class ModelAdapterProto(Protocol):
    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict: ...

@runtime_checkable
class ToolProviderProto(Protocol):
    def get(self, name: str) -> Any: ...
    def names(self) -> list[str]: ...

@runtime_checkable
class SkillProviderProto(Protocol):
    def search(self, query: str) -> list[dict]: ...

@runtime_checkable
class SessionStoreProto(Protocol):
    def append(self, message: dict, kind: str = "message") -> None: ...

@runtime_checkable
class SandboxProto(Protocol):
    def run(self, *args: Any, **kwargs: Any) -> Any: ...

@runtime_checkable
class LoopStrategyProto(Protocol):
    def run_turn(self, *args: Any, **kwargs: Any) -> Any: ...

@runtime_checkable
class SchedulerProto(Protocol):
    def tick(self) -> Any: ...

@runtime_checkable
class UIProto(Protocol):
    def render(self, *args: Any, **kwargs: Any) -> Any: ...

@runtime_checkable
class StorageProto(Protocol):
    def recall(self, *args: Any, **kwargs: Any) -> Any: ...


_KIND_PROTOCOLS: dict[Kind, type] = {
    Kind.MODEL: ModelAdapterProto, Kind.TOOL: ToolProviderProto,
    Kind.SKILL: SkillProviderProto, Kind.SESSION: SessionStoreProto,
    Kind.SANDBOX: SandboxProto, Kind.LOOP: LoopStrategyProto,
    Kind.SCHEDULER: SchedulerProto, Kind.UI: UIProto, Kind.STORAGE: StorageProto,
}


@dataclass
class Component:
    kind: Kind
    name: str
    factory: Callable[[dict], Any]
    explicit: bool = False


@dataclass
class Runtime:
    cfg: dict
    instances: dict[Kind, Any] = field(default_factory=dict)

    def get(self, kind: Kind) -> Any:
        return self.instances.get(kind)


def _default_factories() -> dict[Kind, Component]:
    from .llm import LLMClient
    from .agent import Session, DefaultLoop
    from ..execution.tools import default_registry
    from ..execution import sandbox as sb
    from ..knowledge import skills as sk, memory as mem
    from ..orchestration.automations import AutomationScheduler
    from ..interfaces.ui import ProgressUI

    return {
        Kind.MODEL: Component(Kind.MODEL, "default-llm", lambda c: LLMClient(cfg=c)),
        Kind.TOOL: Component(Kind.TOOL, "default-tools", lambda c: default_registry(c)),
        Kind.SKILL: Component(Kind.SKILL, "default-skills", lambda c: sk),
        Kind.SESSION: Component(Kind.SESSION, "default-session", lambda c: Session(cfg=c)),
        Kind.SANDBOX: Component(Kind.SANDBOX, "default-sandbox", lambda c: sb),
        Kind.LOOP: Component(Kind.LOOP, "default-loop", lambda c: DefaultLoop()),
        Kind.SCHEDULER: Component(Kind.SCHEDULER, "default-sched", lambda c: AutomationScheduler()),
        Kind.UI: Component(Kind.UI, "default-ui", lambda c: ProgressUI()),
        Kind.STORAGE: Component(Kind.STORAGE, "default-storage", lambda c: mem),
    }


def _load_override(token: str) -> Callable[[dict], Any]:
    if ":" not in token:
        raise ComponentError(f"Override must be 'module.path:Attr', got {token!r}")
    mod_name, _, attr = token.partition(":")
    mod = importlib.import_module(mod_name)
    obj = getattr(mod, attr)
    return (lambda c: obj(c)) if callable(obj) else (lambda c: obj)


class CompositionKernel:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.components: dict[Kind, Component] = _default_factories()
        raw = str(self.cfg.get("BAIZE_COMPONENTS", "")).strip()
        if raw:
            for tok in (t.strip() for t in raw.split(",") if t.strip()):
                if "=" in tok:
                    k_str, _, spec = tok.partition("=")
                    k = Kind(k_str.strip())
                    self.components[k] = Component(k, spec, _load_override(spec), explicit=True)

    def assemble(self) -> Runtime:
        rt = Runtime(self.cfg)
        for k, comp in self.components.items():
            inst = comp.factory(self.cfg)
            proto = _KIND_PROTOCOLS[k]
            if not comp.explicit and not isinstance(inst, proto):
                raise ComponentError(f"{k.value} ({comp.name}) does not satisfy {proto.__name__}")
            rt.instances[k] = inst
        return rt


_KERNEL: CompositionKernel | None = None
_RUNTIME: Runtime | None = None


def get_kernel(cfg: dict | None = None) -> CompositionKernel:
    global _KERNEL
    if _KERNEL is None or cfg is not None:
        _KERNEL = CompositionKernel(cfg)
    return _KERNEL


def get_runtime(cfg: dict | None = None) -> Runtime:
    global _RUNTIME
    if _RUNTIME is None or cfg is not None:
        _RUNTIME = get_kernel(cfg).assemble()
    return _RUNTIME


def reset_runtime() -> None:
    global _KERNEL, _RUNTIME
    _KERNEL = None
    _RUNTIME = None


def resolve_sandbox(cfg: dict | None = None) -> Any:
    return get_runtime(cfg).get(Kind.SANDBOX)
