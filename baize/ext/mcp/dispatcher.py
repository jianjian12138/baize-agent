"""MCP JSON-RPC 2.0 method dispatcher."""
from __future__ import annotations

import json
from typing import Any
from ...execution.tools import default_registry


class MCPDispatcher:
    def __init__(self, registry=None) -> None:
        self.registry = registry or default_registry()

    def dispatch(self, req: dict[str, Any]) -> dict[str, Any]:
        rid = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}
        if method == "initialize":
            return {"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2024-11-05", "serverInfo": {"name": "baize-mcp"}}}
        if method == "tools/list":
            tools = [{"name": s["function"]["name"], "description": s["function"]["description"],
                      "inputSchema": s["function"]["parameters"]} for s in self.registry.schemas()]
            return {"jsonrpc": "2.0", "id": rid, "result": {"tools": tools}}
        if method == "tools/call":
            name = params.get("name", "")
            args = params.get("arguments") or {}
            t = self.registry.get(name)
            if not t:
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Unknown tool {name}"}}
            out = t.fn(**args)
            return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": str(out)}]}}
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
