"""Bidirectional stdin/stdout JSONL RPC server."""
from __future__ import annotations

import json
import sys
from typing import Any

from ..core.agent import Agent
from ..core.config import load_config


class StreamJsonEmitter:
    def __init__(self, stream=None) -> None:
        self.stream = stream or sys.stdout

    def emit(self, event: str, data: dict[str, Any] | None = None) -> None:
        self.stream.write(json.dumps({"event": event, **(data or {})}, ensure_ascii=False) + "\n")
        self.stream.flush()


class RpcServer:
    def __init__(self, cfg: dict | None = None, emitter: StreamJsonEmitter | None = None) -> None:
        self.cfg = cfg or load_config()
        self.emitter = emitter or StreamJsonEmitter()

    def handle_line(self, line: str) -> dict[str, Any]:
        req = json.loads(line)
        op = req.get("op", "ping")
        if op == "ping":
            return {"ok": True, "op": "pong"}
        if op == "run":
            res = Agent(cfg=self.cfg).run(req.get("goal", ""))
            return {"ok": True, "session_id": res.session_id, "final_text": res.final_text, "steps": res.steps}
        return {"ok": False, "error": f"Unknown op {op}"}

    def serve(self, stdin=None) -> int:
        inp = stdin or sys.stdin
        for line in inp:
            if not line.strip():
                continue
            try:
                resp = self.handle_line(line)
            except Exception as e:
                resp = {"ok": False, "error": str(e)}
            self.emitter.emit("response", resp)
        return 0
