"""MCP JSON-RPC 2.0 stdio & Streamable HTTP transport."""
from __future__ import annotations

import json
import sys
from typing import Any, IO


def encode_rpc_response(req_id: Any, result: Any = None, error: dict | None = None) -> str:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    return json.dumps(msg, ensure_ascii=False)


class StdioTransport:
    def __init__(self, stdin: IO[str] | None = None, stdout: IO[str] | None = None) -> None:
        self.stdin = stdin or sys.stdin
        self.stdout = stdout or sys.stdout

    def read_message(self) -> dict[str, Any] | None:
        line = self.stdin.readline()
        if not line:
            return None
        return json.loads(line)

    def write_message(self, payload: dict[str, Any]) -> None:
        self.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.stdout.flush()
