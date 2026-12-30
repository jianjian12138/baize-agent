"""Pure-stdlib MCP JSON-RPC 2.0 stdio & HTTP server."""
from __future__ import annotations

from typing import Any
from .dispatcher import MCPDispatcher
from .transport import StdioTransport


class MCPServer:
    def __init__(self, dispatcher: MCPDispatcher | None = None) -> None:
        self.dispatcher = dispatcher or MCPDispatcher()

    def handle(self, req: dict[str, Any]) -> dict[str, Any]:
        return self.dispatcher.dispatch(req)

    def serve_stdio(self) -> None:
        tr = StdioTransport()
        while (msg := tr.read_message()) is not None:
            resp = self.handle(msg)
            if resp:
                tr.write_message(resp)


def serve_mcp_stdio() -> int:
    MCPServer().serve_stdio()
    return 0
