"""Context governance: tiered tool profiles, spillover files, and structured compaction."""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

from .llm import estimate_tokens

MINIMAL_TOOLS = frozenset({"read_file", "write_file", "bash", "list_dir"})
TIERED_CORE_TOOLS = frozenset({"read_file", "write_file", "patch_file", "list_dir", "bash", "tool_search"})


class ToolProfileManager:
    def __init__(self, registry, profile: str = "tiered") -> None:
        self.registry = registry
        self.profile = profile if profile in ("minimal", "tiered", "full") else "tiered"
        self._activated: set[str] = set()

    def active_names(self) -> list[str]:
        all_names = set(self.registry.names())
        if self.profile == "full":
            return sorted(all_names)
        base = MINIMAL_TOOLS if self.profile == "minimal" else TIERED_CORE_TOOLS
        return sorted((base | self._activated) & all_names)

    def deferred_names(self) -> list[str]:
        active = set(self.active_names())
        return sorted(n for n in self.registry.names() if n not in active)

    def activate(self, name: str) -> bool:
        if self.registry.get(name) is None:
            return False
        self._activated.add(name)
        return True

    def active_schemas(self) -> list[dict]:
        active = set(self.active_names())
        return [s for s in self.registry.schemas() if s["function"]["name"] in active]

    def schema_token_estimate(self) -> int:
        return sum(estimate_tokens(str(s)) for s in self.active_schemas())

    def search_and_activate(self, query: str, limit: int = 5) -> list[str]:
        q = (query or "").lower()
        hits = []
        for n in self.registry.names():
            t = self.registry.get(n)
            if t and (q in n.lower() or q in t.description.lower()):
                self._activated.add(n)
                hits.append(n)
                if len(hits) >= limit:
                    break
        return hits


@dataclass
class SpilloverResult:
    spilled: bool
    preview: str
    path: str = ""
    original_bytes: int = 0


def spill_tool_output(text: str, spillover_dir: str | Path, max_bytes: int = 8192) -> SpilloverResult:
    raw = text.encode("utf-8", errors="replace")
    if len(raw) <= max_bytes:
        return SpilloverResult(False, text, "", len(raw))
    d = Path(spillover_dir)
    d.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256(raw).hexdigest()[:12]
    p = d / f"spill_{int(time.time())}_{h}.txt"
    p.write_bytes(raw)
    head = text[: max_bytes // 2]
    return SpilloverResult(True, f"{head}\n...[spilled {len(raw)} bytes to {p}]", str(p), len(raw))


def estimate_messages_tokens(messages: list[dict]) -> int:
    return sum(estimate_tokens(str(m.get("content", ""))) + 4 for m in messages)


def estimate_context_ratio(messages: list[dict], budget_tokens: int = 64000) -> float:
    return estimate_messages_tokens(messages) / max(1, budget_tokens)


@dataclass
class CompactionReport:
    before_tokens: int
    after_tokens: int
    dropped_messages: int
    summary_text: str


def compact_messages_structured(messages: list[dict], keep_recent: int = 8) -> tuple[list[dict], CompactionReport]:
    before = estimate_messages_tokens(messages)
    if len(messages) <= keep_recent + 1:
        return list(messages), CompactionReport(before, before, 0, "")
    head = messages[:-keep_recent]
    tail = messages[-keep_recent:]
    bullets = [f"- {m.get('role','?')}: {str(m.get('content',''))[:120]}" for m in head if m.get("role") != "system"]
    summary = "Compacted context:\n" + "\n".join(bullets[:20])
    sys_msgs = [m for m in head if m.get("role") == "system"]
    compacted = sys_msgs + [{"role": "system", "content": summary}] + tail
    after = estimate_messages_tokens(compacted)
    return compacted, CompactionReport(before, after, len(head) - len(sys_msgs), summary)
