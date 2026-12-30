"""SSE real-time token & event streaming for /run/stream."""
from __future__ import annotations

import json
from typing import Any
from ...core.agent import Agent


def handle_run_stream(handler: Any, body: dict[str, Any], cfg: dict[str, Any]) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.send_header("Cache-Control", "no-cache")
    handler.end_headers()

    def _send(event: str, data: dict) -> None:
        chunk = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
        handler.wfile.write(chunk)
        handler.wfile.flush()

    res = Agent(cfg=cfg, on_event=_send, on_token=lambda t: _send("token", {"text": t})).run(body.get("goal", ""))
    _send("done", {"session_id": res.session_id, "final_text": res.final_text, "steps": res.steps})
