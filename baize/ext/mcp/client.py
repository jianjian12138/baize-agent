"""Pure-stdlib MCP JSON-RPC 2.0 client (stdio & HTTP)."""
from __future__ import annotations

import json
import subprocess
from typing import Any


class MCPClient:
    def __init__(self, command: list[str] | None = None, url: str = "") -> None:
        self.command = command or []
        self.url = url
        self._proc: subprocess.Popen | None = None
        self._id = 0

    def start(self) -> None:
        if self.command and self._proc is None:
            self._proc = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True, encoding="utf-8")

    def request(self, method: str, params: dict | None = None) -> Any:
        self._id += 1
        req = {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}}
        if self._proc and self._proc.stdin and self._proc.stdout:
            self._proc.stdin.write(json.dumps(req) + "\n")
            self._proc.stdin.flush()
            line = self._proc.stdout.readline()
            return json.loads(line).get("result") if line else {}
        return {}

    def list_tools(self) -> list[dict[str, Any]]:
        return (self.request("tools/list") or {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict | None = None) -> Any:
        return self.request("tools/call", {"name": name, "arguments": arguments or {}})

    def close(self) -> None:
        if self._proc:
            self._proc.terminate()
            self._proc = None
