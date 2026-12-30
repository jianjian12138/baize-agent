"""Zero-dep automation scheduler with interval/NL schedule parsing."""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def _to_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _from_iso(s: str) -> float:
    return datetime.fromisoformat(s).timestamp() if s else 0.0


def parse_nl_schedule(text: str) -> str:
    low = (text or "").lower()
    if (m := re.search(r"every\s+(\d+)\s*(s|sec|second|m|min|minute|h|hour)", low)):
        n, u = int(m.group(1)), m.group(2)[0]
        mult = 1 if u == "s" else (60 if u == "m" else 3600)
        return f"interval:{n * mult}"
    return "interval:3600"


@dataclass
class AutomationSpec:
    id: str
    schedule_type: str = "recurring"
    rrule: str = "interval:60"
    goal: str = ""
    created_at: str = ""
    last_run: str = ""
    enabled: bool = True


class AutomationStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> list[AutomationSpec]:
        if not self.path.exists():
            return []
        return [AutomationSpec(**x) for x in json.loads(self.path.read_text(encoding="utf-8"))]

    def save(self, spec: AutomationSpec) -> None:
        items = {s.id: s for s in self.load()}
        items[spec.id] = spec
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps([asdict(s) for s in items.values()], indent=2), encoding="utf-8")

    def get(self, spec_id: str) -> AutomationSpec | None:
        return next((s for s in self.load() if s.id == spec_id), None)


class AutomationScheduler:
    def __init__(self, store: AutomationStore | None = None, clock: Callable[[], float] | None = None,
                 runner: Callable[[AutomationSpec], Any] | None = None) -> None:
        self.store = store
        self.clock = clock or time.time
        self.runner = runner or (lambda spec: {"ok": True, "id": spec.id})

    def due_now(self) -> list[AutomationSpec]:
        if not self.store:
            return []
        now = self.clock()
        due = []
        for s in self.store.load():
            if not s.enabled:
                continue
            interval = int(s.rrule.split(":", 1)[1]) if s.rrule.startswith("interval:") else 60
            last = _from_iso(s.last_run) if s.last_run else _from_iso(s.created_at)
            if now - last >= interval:
                due.append(s)
        return due

    def tick(self) -> list[Any]:
        out = []
        now = self.clock()
        for s in self.due_now():
            res = self.runner(s)
            s.last_run = _to_iso(now)
            if self.store:
                self.store.save(s)
            out.append(res)
        return out
