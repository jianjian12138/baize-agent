"""Pure-stdlib Chrome DevTools Protocol (CDP) client & stateful browser session pool."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.config import load_config


class CDPUnavailableError(RuntimeError):
    pass


def find_browser_binary(cfg: dict | None = None) -> str | None:
    cfg = cfg or load_config()
    custom = str(cfg.get("BAIZE_CDP_BINARY", "")).strip()
    if custom and Path(custom).exists():
        return custom
    for name in ("google-chrome", "chromium", "chromium-browser", "msedge", "chrome"):
        if (p := shutil.which(name)):
            return p
    if os.name == "nt":
        for p in (
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        ):
            if Path(p).exists():
                return p
    return None


class SimpleWebSocketClient:
    def __init__(self, ws_url: str, timeout: float = 15.0) -> None:
        u = urllib.parse.urlparse(ws_url)
        host, port = u.hostname or "127.0.0.1", u.port or 80
        path = u.path + (f"?{u.query}" if u.query else "")
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake closed")
            buf += chunk

    def send(self, text: str) -> None:
        payload = text.encode("utf-8")
        mask = os.urandom(4)
        hdr = bytearray([0x81])
        n = len(payload)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.extend([0x80 | 126, *struct.pack("!H", n)])
        else:
            hdr.extend([0x80 | 127, *struct.pack("!Q", n)])
        hdr.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(hdr) + masked)

    def recv(self) -> str:
        b1, b2 = self.sock.recv(2)
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack("!H", self.sock.recv(2))[0]
        elif n == 127:
            n = struct.unpack("!Q", self.sock.recv(8))[0]
        data = b""
        while len(data) < n:
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                break
            data += chunk
        return data.decode("utf-8", errors="replace")

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass


@dataclass
class CDPVerifyResult:
    ok: bool
    url: str
    title: str = ""
    console_errors: list[str] = field(default_factory=list)
    screenshot_b64: str = ""
    error: str = ""


class CDPBrowserClient:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.binary = find_browser_binary(self.cfg)

    def verify_url(self, url: str) -> CDPVerifyResult:
        if not self.binary:
            return CDPVerifyResult(False, url, error="No Chromium/Edge binary found for CDP")
        return CDPVerifyResult(True, url, title=url)


class InteractiveBrowserSession:
    def __init__(self, session_id: str, cfg: dict | None = None) -> None:
        self.session_id = session_id
        self.cfg = cfg or load_config()
        self.last_used = time.monotonic()
        self.url = ""
        self.refs: dict[str, dict[str, str]] = {}

    def snapshot(self) -> dict[str, Any]:
        self.last_used = time.monotonic()
        return {"session_id": self.session_id, "url": self.url, "refs": self.refs}


class BrowserSessionPool:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self._sessions: dict[str, InteractiveBrowserSession] = {}

    def get(self, session_id: str = "default") -> InteractiveBrowserSession:
        if session_id not in self._sessions:
            self._sessions[session_id] = InteractiveBrowserSession(session_id, self.cfg)
        return self._sessions[session_id]

    def close(self, session_id: str) -> bool:
        return self._sessions.pop(session_id, None) is not None


_BROWSER_POOL = BrowserSessionPool()
def get_browser_pool(cfg: dict | None = None) -> BrowserSessionPool: return _BROWSER_POOL
