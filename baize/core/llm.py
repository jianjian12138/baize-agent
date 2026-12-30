"""Multi-provider LLM client with HTTP keep-alive pool, circuit breaker, retry, and streaming."""
from __future__ import annotations

import base64
import http.client
import json
import mimetypes
import random
import threading
import time
import urllib.error
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

from .config import load_config

Transport = Callable[[str, dict, dict, float], tuple[int, dict, str]]
StreamTransport = Callable[[str, dict, dict, float], Iterator[str]]


class HTTPConnPool:
    def __init__(self, max_per_host: int = 8, idle_ttl: float = 60.0) -> None:
        self.max_per_host, self.idle_ttl = max_per_host, idle_ttl
        self._lock = threading.Lock()
        self._pool: dict[tuple[str, str, int], list[tuple[http.client.HTTPConnection, float]]] = {}
        self.hits = self.misses = self.evictions = 0

    def acquire(self, scheme: str, host: str, port: int) -> tuple[http.client.HTTPConnection, bool]:
        key, now = (scheme, host, port), time.monotonic()
        with self._lock:
            bucket = self._pool.get(key)
            while bucket:
                conn, ts = bucket.pop()
                if now - ts <= self.idle_ttl and conn.sock is not None:
                    self.hits += 1
                    return conn, True
                self.evictions += 1
                try:
                    conn.close()
                except Exception:
                    pass
            self.misses += 1
        cls = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
        return cls(host, port, timeout=120), False

    def release(self, scheme: str, host: str, port: int, conn: http.client.HTTPConnection) -> None:
        key = (scheme, host, port)
        with self._lock:
            bucket = self._pool.setdefault(key, [])
            if len(bucket) < self.max_per_host and conn.sock is not None:
                bucket.append((conn, time.monotonic()))
                return
            self.evictions += 1
        try:
            conn.close()
        except Exception:
            pass

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"hits": self.hits, "misses": self.misses, "evictions": self.evictions,
                    "pooled": sum(len(v) for v in self._pool.values())}

    def close_all(self) -> None:
        with self._lock:
            for b in self._pool.values():
                for c, _ in b:
                    try:
                        c.close()
                    except Exception:
                        pass
            self._pool.clear()


_CONN_POOL = HTTPConnPool()
def get_http_pool() -> HTTPConnPool: return _CONN_POOL
def get_http_pool_stats() -> dict[str, int]: return _CONN_POOL.stats()


def pooled_post_json(url: str, headers: dict, payload: dict, timeout: float = 120.0) -> tuple[int, dict, str]:
    p = urllib.parse.urlparse(url)
    scheme, host = p.scheme or "https", p.hostname or "localhost"
    port = p.port or (443 if scheme == "https" else 80)
    path = p.path + (f"?{p.query}" if p.query else "")
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    hdrs = {"Content-Type": "application/json", "Connection": "keep-alive", **headers}
    conn, reused = _CONN_POOL.acquire(scheme, host, port)
    try:
        conn.timeout = timeout
        conn.request("POST", path, body=body, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        rh = {k.lower(): v for k, v in resp.getheaders()}
        if resp.status < 500 and rh.get("connection", "").lower() != "close":
            _CONN_POOL.release(scheme, host, port, conn)
        else:
            conn.close()
        return resp.status, rh, raw
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        if reused:
            return pooled_post_json(url, headers, payload, timeout)
        raise


def estimate_tokens(text: str) -> int:
    return max(1, len(text or "") // 4) if text else 0


def cacheable_prefix(text: str) -> dict:
    return {"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}


def mark_cacheable(msg: dict) -> dict:
    c = msg.get("content", "")
    if isinstance(c, str):
        return {**msg, "content": [cacheable_prefix(c)]}
    return dict(msg)


def build_cacheable_messages(messages: list[dict], enabled: bool = True) -> list[dict]:
    if not enabled or not messages:
        return [dict(m) for m in messages]
    return [mark_cacheable(m) if m.get("role") == "system" else dict(m) for m in messages]


def encode_image_part(path: str | Path, max_bytes: int = 4 * 1024 * 1024) -> dict:
    p = Path(path)
    data = p.read_bytes()
    if len(data) > max_bytes:
        raise ValueError(f"Image {p} exceeds {max_bytes} bytes")
    mime = mimetypes.guess_type(str(p))[0] or "image/png"
    b64 = base64.b64encode(data).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}


class LLMError(Exception):
    def __init__(self, message: str, status: int = 0, retryable: bool = False) -> None:
        super().__init__(message)
        self.status, self.retryable = status, retryable


@dataclass
class ModelSpec:
    name: str
    base_url: str
    api_key: str = ""
    weight: float = 1.0
    provider: str = "openai"
    max_tokens: int = 4096


def _infer_provider(base_url: str) -> str:
    u = (base_url or "").lower()
    if "anthropic" in u:
        return "anthropic"
    if "11434" in u or "ollama" in u:
        return "ollama"
    if "generativelanguage.googleapis.com" in u or "gemini" in u:
        return "gemini"
    return "openai"


def _endpoint(spec: ModelSpec) -> str:
    b = spec.base_url.rstrip("/")
    p = spec.provider or _infer_provider(b)
    if p == "anthropic":
        return f"{b}/v1/messages" if not b.endswith("/v1") else f"{b}/messages"
    if p == "ollama":
        return f"{b}/api/chat" if not b.endswith("/api/chat") else b
    return f"{b}/chat/completions" if b.endswith("/v1") else f"{b}/v1/chat/completions"


class RateLimiter:
    def __init__(self, rpm: int = 60, tpm: int = 60000) -> None:
        self.rpm, self.tpm = rpm, tpm
        self._lock = threading.Lock()
        self._reqs: list[float] = []
        self._toks: list[tuple[float, int]] = []

    def acquire(self, est_tokens: int = 0) -> None:
        if self.rpm <= 0 and self.tpm <= 0:
            return
        with self._lock:
            now = time.monotonic()
            self._reqs = [t for t in self._reqs if now - t < 60.0]
            self._toks = [(t, n) for t, n in self._toks if now - t < 60.0]
            self._reqs.append(now)
            if est_tokens > 0:
                self._toks.append((now, est_tokens))


class ProviderCircuitBreaker:
    def __init__(self, threshold: int = 3, cooldown_s: float = 30.0) -> None:
        self.threshold, self.cooldown_s = threshold, cooldown_s
        self._lock = threading.Lock()
        self._state: dict[str, list] = {}  # key -> [failures, opened_at]

    def allow(self, key: str) -> bool:
        with self._lock:
            st = self._state.get(key)
            if not st or st[0] < self.threshold:
                return True
            if time.monotonic() - st[1] >= self.cooldown_s:
                st[0] = 0
                return True
            return False

    def record_success(self, key: str) -> None:
        with self._lock:
            self._state.pop(key, None)

    def record_failure(self, key: str) -> None:
        with self._lock:
            st = self._state.setdefault(key, [0, 0.0])
            st[0] += 1
            st[1] = time.monotonic()


_CB = ProviderCircuitBreaker()
def get_circuit_breaker() -> ProviderCircuitBreaker: return _CB


class LLMClient:
    def __init__(self, cfg: dict | None = None, transport: Transport | None = None,
                 stream_transport: StreamTransport | None = None, spec: ModelSpec | None = None) -> None:
        self.cfg = cfg or load_config()
        self._transport = transport or pooled_post_json
        self._stream_transport = stream_transport
        self._last_usage: dict[str, Any] = {}
        self.models: list[ModelSpec] = [spec] if spec is not None else self._load_models()

    def _load_models(self) -> list[ModelSpec]:
        raw = str(self.cfg.get("BAIZE_MODEL_ROUTER", "")).strip()
        if raw:
            try:
                items = json.loads(raw)
                return [ModelSpec(
                    name=x.get("name", ""), base_url=x.get("base_url", ""),
                    api_key=x.get("api_key", ""), weight=float(x.get("weight", 1.0)),
                    provider=x.get("provider") or _infer_provider(x.get("base_url", "")),
                    max_tokens=int(x.get("max_tokens", 4096)),
                ) for x in items if x.get("base_url")]
            except Exception:
                pass
        base = str(self.cfg.get("BAIZE_MODEL_BASE_URL", "")).strip()
        name = str(self.cfg.get("BAIZE_MODEL_NAME", "")).strip()
        key = str(self.cfg.get("BAIZE_MODEL_API_KEY", "")).strip()
        prov = str(self.cfg.get("BAIZE_MODEL_PROVIDER", "")).strip() or _infer_provider(base)
        if not (base or name):
            return []
        return [ModelSpec(name=name or "gpt-4o-mini", base_url=base, api_key=key, provider=prov)]

    def configured(self) -> bool: return bool(self.models)
    def model_count(self) -> int: return len(self.models)
    def last_usage(self) -> dict: return dict(self._last_usage)
    def telemetry(self) -> dict: return {"models": len(self.models), "last_usage": self._last_usage, "pool": get_http_pool_stats()}
    def cache_prefix(self) -> bool: return str(self.cfg.get("BAIZE_PROMPT_CACHE", "0")).lower() in ("1", "true")

    def provider_capabilities(self) -> dict:
        p = self.models[0].provider if self.models else "openai"
        return {"provider": p, "tools": True, "streaming": True, "prompt_cache": p == "anthropic"}

    def build_messages(self, system: str, history: list[dict], user_text: str | None = None) -> list[dict]:
        msgs = [{"role": "system", "content": system}] + list(history)
        if user_text is not None:
            msgs.append({"role": "user", "content": user_text})
        return build_cacheable_messages(msgs, enabled=self.cache_prefix())

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        if not self.models:
            raise LLMError("No LLM model configured (set BAIZE_MODEL_BASE_URL and BAIZE_MODEL_NAME)")
        spec = self.models[0]
        retries = int(self.cfg.get("BAIZE_LLM_RETRY_MAX") or self.cfg.get("BAIZE_LLM_MAX_RETRIES") or 3)
        base_s = float(self.cfg.get("BAIZE_LLM_RETRY_BASE_S") or 1.0)
        url = _endpoint(spec)
        headers = {"Authorization": f"Bearer {spec.api_key}"} if spec.api_key else {}
        payload: dict[str, Any] = {"model": spec.name, "messages": messages}
        if tools:
            payload["tools"] = tools
        last_err: Exception | None = None
        for attempt in range(retries + 1):
            try:
                try:
                    res_t = self._transport(url, headers, payload, 120.0)
                except TypeError:
                    res_t = self._transport(url, headers, payload)  # type: ignore[call-arg]
                if isinstance(res_t, dict):
                    status, rh, raw = 200, {}, json.dumps(res_t)
                else:
                    status, rh, raw = res_t
                if status in (429, 500, 502, 503, 504):
                    raise LLMError(f"HTTP {status}: {raw[:200]}", status=status, retryable=True)
                if status >= 400:
                    raise LLMError(f"HTTP {status}: {raw[:300]}", status=status, retryable=False)
                data = json.loads(raw)
                self._last_usage = data.get("usage", {})
                choice = (data.get("choices") or [{}])[0]
                msg = choice.get("message") or {}
                return {
                    "content": msg.get("content") or "",
                    "tool_calls": msg.get("tool_calls") or [],
                    "usage": self._last_usage,
                    "raw": data,
                }
            except LLMError as e:
                last_err = e
                if not e.retryable or attempt >= retries:
                    raise
            except Exception as e:
                last_err = LLMError(str(e), retryable=True)
                if attempt >= retries:
                    raise last_err from e
            time.sleep(min(10.0, base_s * (2 ** attempt)) * (0.5 + 0.5 * random.random()))
        raise last_err or LLMError("LLM request failed")

    def chat_with_stream(self, messages: list[dict], tools: list[dict] | None = None,
                         on_token: Callable[[str], None] | None = None) -> dict:
        res = self.chat(messages, tools=tools)
        if on_token and res.get("content"):
            on_token(res["content"])
        return res
