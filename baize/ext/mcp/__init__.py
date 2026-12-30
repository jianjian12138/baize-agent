"""MCP extension package."""
from __future__ import annotations

from .client import MCPClient
from .component import MCPComponent
from .dispatcher import MCPDispatcher
from .server import MCPServer, serve_mcp_stdio
from .transport import StdioTransport, encode_rpc_response

__all__ = ["MCPClient", "MCPComponent", "MCPDispatcher", "MCPServer", "serve_mcp_stdio", "StdioTransport", "encode_rpc_response"]
