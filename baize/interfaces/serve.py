"""Modular HTTP/SSE server with persistent SQLite WAL jobs and graceful shutdown."""
from __future__ import annotations

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from ..core.config import load_config
from .server.jobs import JobStore, SlidingWindowRateLimiter
from .server.routes_get import dispatch_get
from .server.routes_post import dispatch_post
from .server.security import emit_cors, is_authorized, req_path
from .server.streaming import handle_run_stream

_JOB_STORE: JobStore | None = None
_RATE_LIMITER: SlidingWindowRateLimiter | None = None
_SHUTTING_DOWN = False
STUB_ROUTES: dict[str, str] = {}
RETIRED_ROUTES: tuple[str, ...] = ("/v1/legacy", "/api/v1/old")


def get_job_store(cfg: dict | None = None) -> JobStore:
    global _JOB_STORE
    if _JOB_STORE is None or cfg is not None:
        _JOB_STORE = JobStore(cfg=cfg)
    return _JOB_STORE


def check_http_rate_limit(client_ip: str, cfg: dict | None = None) -> bool:
    global _RATE_LIMITER
    cfg = cfg or load_config()
    if _RATE_LIMITER is None:
        _RATE_LIMITER = SlidingWindowRateLimiter(int(cfg.get("BAIZE_HTTP_RPM", 0)))
    return _RATE_LIMITER.allow(client_ip)


def is_shutting_down() -> bool:
    return _SHUTTING_DOWN


def set_shutting_down(val: bool) -> None:
    global _SHUTTING_DOWN
    _SHUTTING_DOWN = bool(val)


class Handler(BaseHTTPRequestHandler):
    cfg: dict = {}

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send(self, code: int, ctype: str, body: bytes, head_only: bool = False) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        emit_cors(self, self.cfg or load_config())
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self._send(204, "text/plain", b"", head_only=True)

    def do_HEAD(self) -> None:
        cfg = self.cfg or load_config()
        u = urllib.parse.urlparse(self.path)
        code, ctype, body = dispatch_get(u.path, u.query, cfg, get_job_store(cfg))
        self._send(code, ctype, body, head_only=True)

    def do_GET(self) -> None:
        cfg = self.cfg or load_config()
        if not check_http_rate_limit(self.client_address[0], cfg):
            self._send(429, "application/json", b'{"error":"rate limit exceeded"}')
            return
        u = urllib.parse.urlparse(self.path)
        code, ctype, body = dispatch_get(u.path, u.query, cfg, get_job_store(cfg))
        self._send(code, ctype, body)

    def do_POST(self) -> None:
        cfg = self.cfg or load_config()
        if not check_http_rate_limit(self.client_address[0], cfg):
            self._send(429, "application/json", b'{"error":"rate limit exceeded"}')
            return
        if not is_authorized(self.headers, cfg):
            self._send(401, "application/json", b'{"error":"unauthorized"}')
            return
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send(400, "application/json", b'{"error":"invalid json"}')
            return
        p = req_path(self.path)
        if p == "/run/stream":
            handle_run_stream(self, body, cfg)
            return
        code, obj = dispatch_post(p, body, cfg, get_job_store(cfg))
        self._send(code, "application/json", json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))


def serve(host: str | None = None, port: int | None = None, cfg: dict | None = None) -> int:
    cfg = cfg or load_config()
    h = host or str(cfg.get("BAIZE_SERVE_HOST", "127.0.0.1"))
    p = int(port if port is not None else cfg.get("BAIZE_SERVE_PORT", 8787))

    class _H(Handler):
        pass
    _H.cfg = cfg
    srv = ThreadingHTTPServer((h, p), _H)
    print(f"Baize server listening on http://{h}:{p}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0
