"""MCP component adapter for CompositionKernel."""
from __future__ import annotations
from .client import MCPClient


class MCPComponent:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or {}
        self.clients: list[MCPClient] = []
