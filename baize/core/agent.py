"""Autonomous agent loop with streaming, read-only concurrency, checkpoints, and compaction."""
from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import __version__
from .autonomy import AutonomyPolicy, READONLY_TOOLS, build_policy, resolve_mode
from .config import ROOT, load_config, redact
from .context_engine import (
    ToolProfileManager, compact_messages_structured, estimate_context_ratio, spill_tool_output,
)
from .cost_ledger import get_cost_ledger
from .llm import LLMClient, LLMError, encode_image_part
from .plugin import registry as plugin_registry
from .runtime_ctx import current_workspace

MAX_OBSERVATION_CHARS = 8000
COMPRESSED_OBSERVATION_CHARS = 400
KEEP_RECENT_MESSAGES = 8
COT_SYSTEM_INSTRUCTION = (
    "When facing complex tasks, multi-step decisions, or ambiguous situations, "
    "begin with a <thinking>...</thinking> block outlining your reasoning before acting."
)


class Session:
    def __init__(self, session_id: str | None = None, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.id = session_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.dir = Path(self.cfg["BAIZE_SESSIONS_DIR"])
        self.dir.mkdir(parents=True, exist_ok=True)
        self.file = self.dir / f"{self.id}.jsonl"
        self.messages: list[dict] = []
        self._lock = threading.RLock()
        if self.file.exists():
            self._load()

    def _load(self) -> None:
        for line in self.file.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(line)
                if rec.get("kind") == "message":
                    self.messages.append(rec["message"])
            except json.JSONDecodeError:
                continue

    def append(self, message: dict, kind: str = "message") -> None:
        stored = message
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            clean = message["content"].replace("\r\n", "\n")
            stored = {**message, "content": redact(clean)}
            if kind == "message":
                message["content"] = clean
        with self._lock:
            if kind == "message":
                self.messages.append(message)
            rec = {"kind": kind, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "message": stored}
            with self.file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def append_record(self, rec: dict) -> None:
        with self._lock, self.file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def recall_context(goal: str, cfg: dict | None = None) -> str:
    try:
        from ..knowledge import memory as memory_mod
        hits = memory_mod.recall(goal, cfg=cfg, limit=5)
        if hits:
            return "Relevant memory:\n" + "\n".join(f"- {h.get('text','')[:200]}" for h in hits)
    except Exception:
        pass
    return ""


def build_system_prompt(role: str = "executor", cfg: dict | None = None,
                        registry: Any = None, extra: str = "", goal: str = "") -> str:
    cfg = cfg or load_config()
    parts = [f"You are Baize Agent v{__version__} (role={role}).", COT_SYSTEM_INSTRUCTION]
    ws = current_workspace(Path(cfg.get("BAIZE_WORKSPACE_DIR", str(ROOT))))
    parts.append(f"Workspace: {ws}")
    if registry is not None:
        parts.append(f"Available tools: {', '.join(registry.names())}")
    if goal:
        mem = recall_context(goal, cfg)
        if mem:
            parts.append(mem)
    if extra:
        parts.append(extra)
    return "\n\n".join(parts)


def compress_context(messages: list[dict], max_chars: int = 60000) -> list[dict]:
    total = sum(len(str(m.get("content", ""))) for m in messages)
    if total <= max_chars or len(messages) <= KEEP_RECENT_MESSAGES + 1:
        return messages
    compacted, _ = compact_messages_structured(messages, keep_recent=KEEP_RECENT_MESSAGES)
    return compacted


@dataclass
class AgentResult:
    session_id: str
    final_text: str
    steps: int
    tool_calls: int
    stopped_reason: str
    transcript: list[dict] = field(default_factory=list)
    checkpoint_id: str = ""
    rolled_back: bool = False


class DefaultLoop:
    name = "default"
    def run_turn(self, agent: "Agent", messages: list[dict], schemas: list[dict]) -> dict:
        if agent.on_token is not None:
            return agent.client.chat_with_stream(messages, tools=schemas, on_token=agent.on_token)
        return agent.client.chat(messages, tools=schemas)


class ProgrammaticLoop(DefaultLoop):
    name = "programmatic"


def get_loop_strategy(cfg: dict | None = None):
    m = resolve_mode(cfg)
    return ProgrammaticLoop() if m.get("loop") == "programmatic" else DefaultLoop()


class Agent:
    def __init__(self, role: str = "executor", cfg: dict | None = None, client: LLMClient | None = None,
                 registry=None, session: Session | None = None, on_event=None, hooks=None,
                 plan_mode: bool | None = None, autonomy=None, loop_strategy=None, on_token=None,
                 auto_rollback: bool | None = None, enable_checkpoint: bool | None = None,
                 approval_callback=None, tool_profile: str | None = None,
                 spillover_bytes: int | None = None, context_budget_tokens: int | None = None,
                 compact_ratio: float | None = None) -> None:
        self.cfg = cfg or load_config()
        self.role = role
        self.client = client or LLMClient(cfg=self.cfg)
        if registry is None:
            from ..execution.tools import default_registry
            registry = default_registry(self.cfg)
        self.registry = registry
        self.session = session or Session(cfg=self.cfg)
        self.on_event = on_event
        self.hooks = hooks
        self.on_token = on_token
        self.autonomy = autonomy if isinstance(autonomy, AutonomyPolicy) else build_policy(self.cfg)
        if plan_mode is not None:
            self.autonomy.plan_mode = bool(plan_mode)
        self.loop_strategy = loop_strategy or get_loop_strategy(self.cfg)
        self.auto_rollback = bool(auto_rollback) if auto_rollback is not None else str(self.cfg.get("BAIZE_AUTO_ROLLBACK", "0")) in ("1", "true")
        self.enable_checkpoint = bool(enable_checkpoint) if enable_checkpoint is not None else str(self.cfg.get("BAIZE_CHECKPOINT", "0")) in ("1", "true")
        self.approval_callback = approval_callback
        self.profile_mgr = ToolProfileManager(self.registry, tool_profile or str(self.cfg.get("BAIZE_TOOL_PROFILE", "tiered")))
        self.spillover_bytes = spillover_bytes or int(self.cfg.get("BAIZE_SPILLOVER_BYTES", 8192))
        self.context_budget_tokens = context_budget_tokens or int(self.cfg.get("BAIZE_CONTEXT_BUDGET_TOKENS", 64000))
        self.compact_ratio = compact_ratio or float(self.cfg.get("BAIZE_COMPACT_RATIO", 0.75))

    def _emit(self, kind: str, data: dict) -> None:
        if self.on_event:
            try:
                self.on_event(kind, data)
            except Exception:
                pass

    def _exec_tool(self, name: str, args: dict) -> str:
        ok, reason = self.autonomy.allow(name, args)
        if not ok:
            return f"BLOCKED: {reason}"
        if self.hooks:
            dec = self.hooks.run("PreToolUse", {"tool": name, "args": args})
            if not getattr(dec, "allowed", True):
                return f"BLOCKED by hook: {getattr(dec, 'reason', '')}"
        if self.approval_callback and name not in READONLY_TOOLS:
            if not self.approval_callback(name, args):
                return f"DENIED by user approval: {name}"
        t = self.registry.get(name)
        if t is None:
            return f"Unknown tool: {name}"
        if (err := self.registry._validate_args(t, args)):
            return f"Invalid arguments for {name}: {err}"
        try:
            out = str(t.fn(**args))
        except Exception as e:
            out = f"Tool error ({name}): {e}"
        if len(out.encode("utf-8", errors="replace")) > self.spillover_bytes:
            spill_dir = Path(self.cfg["BAIZE_PERSISTENCE_DIR"]) / "spillover"
            out = spill_tool_output(out, spill_dir, self.spillover_bytes).preview
        if len(out) > MAX_OBSERVATION_CHARS:
            out = out[:MAX_OBSERVATION_CHARS] + "\n...[truncated]"
        return out

    def run(self, goal: str, extra_system: str = "", images: list[str] | None = None) -> AgentResult:
        plugin_registry.discover(self.cfg)
        sys_prompt = build_system_prompt(self.role, self.cfg, self.registry, extra_system, goal)
        user_content: Any = goal
        if images:
            user_content = [{"type": "text", "text": goal}] + [encode_image_part(p) for p in images]
        self.session.append({"role": "user", "content": user_content})

        max_steps = int(self.cfg.get("BAIZE_AGENT_MAX_STEPS", 24))
        steps = tool_calls = 0
        recent_calls: list[str] = []
        final_text, stopped = "", "max_steps"

        for step in range(1, max_steps + 1):
            steps = step
            msgs = [{"role": "system", "content": sys_prompt}] + list(self.session.messages)
            if estimate_context_ratio(msgs, self.context_budget_tokens) >= self.compact_ratio:
                msgs = compress_context(msgs, max_chars=int(self.cfg.get("BAIZE_CONTEXT_COMPRESS_CHARS", 60000)))
            try:
                resp = self.loop_strategy.run_turn(self, msgs, self.profile_mgr.active_schemas())
            except LLMError as e:
                final_text, stopped = f"LLM error: {e}", "error"
                break

            usage = resp.get("usage") or {}
            if usage:
                get_cost_ledger(self.cfg).record(self.session.id, "default", int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0)))
                self.autonomy.record_tokens(int(usage.get("total_tokens", 0)))

            content = resp.get("content") or ""
            tcs = resp.get("tool_calls") or []
            self.session.append({"role": "assistant", "content": content, **({"tool_calls": tcs} if tcs else {})})
            self._emit("assistant", {"step": step, "content": content, "tool_calls": len(tcs)})

            if not tcs:
                final_text, stopped = content, "completed"
                break

            # Read-only parallel batching, mutating sequential
            parsed: list[tuple[str, str, dict]] = []
            for tc in tcs:
                fn = tc.get("function") or {}
                tname = fn.get("name", "")
                raw_args = fn.get("arguments", "{}")
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except Exception:
                    args = {}
                parsed.append((tc.get("id", uuid.uuid4().hex[:8]), tname, args))
                tool_calls += 1

            sig = "|".join(f"{n}:{json.dumps(a, sort_keys=True)}" for _, n, a in parsed)
            recent_calls.append(sig)
            win = int(self.cfg.get("BAIZE_LOOP_DETECT_WINDOW", 3))
            if len(recent_calls) >= win and len(set(recent_calls[-win:])) == 1:
                final_text, stopped = "Stopped: repetitive tool loop detected.", "loop_detected"
                break

            if all(n in READONLY_TOOLS for _, n, _ in parsed) and len(parsed) > 1:
                with ThreadPoolExecutor(max_workers=min(8, len(parsed))) as ex:
                    outs = list(ex.map(lambda item: self._exec_tool(item[1], item[2]), parsed))
            else:
                outs = [self._exec_tool(n, a) for _, n, a in parsed]

            for (tc_id, tname, _), out in zip(parsed, outs):
                self.session.append({"role": "tool", "tool_call_id": tc_id, "name": tname, "content": out})
                self._emit("tool", {"step": step, "name": tname, "output": out[:200]})

        return AgentResult(self.session.id, final_text, steps, tool_calls, stopped, list(self.session.messages))
