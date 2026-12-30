"""OpenTelemetry W3C TraceContext & OTLP/HTTP JSON span exporter."""
from __future__ import annotations

import contextlib
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterator


def new_trace_id() -> str: return uuid.uuid4().hex
def new_span_id() -> str: return uuid.uuid4().hex[:16]


def format_traceparent(trace_id: str, span_id: str, sampled: bool = True) -> str:
    return f"00-{trace_id}-{span_id}-{'01' if sampled else '00'}"


def parse_traceparent(header: str) -> tuple[str, str, bool] | None:
    parts = (header or "").strip().split("-")
    if len(parts) != 4 or len(parts[1]) != 32 or len(parts[2]) != 16:
        return None
    return parts[1], parts[2], parts[3] == "01"


@dataclass
class OTelSpan:
    name: str
    trace_id: str
    span_id: str
    start_ns: int = field(default_factory=time.time_ns)
    end_ns: int = 0
    attributes: dict[str, Any] = field(default_factory=dict)


class Tracer:
    def __init__(self) -> None:
        self.spans: list[OTelSpan] = []

    @contextlib.contextmanager
    def start_span(self, name: str, trace_id: str | None = None, **attrs: Any) -> Iterator[OTelSpan]:
        sp = OTelSpan(name, trace_id or new_trace_id(), new_span_id(), attributes=dict(attrs))
        try:
            yield sp
        finally:
            sp.end_ns = time.time_ns()
            self.spans.append(sp)

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        return [{"name": s.name, "trace_id": s.trace_id, "span_id": s.span_id,
                 "duration_ms": round((s.end_ns - s.start_ns) / 1e6, 3)} for s in self.spans[-limit:]]


_TRACER = Tracer()
def get_tracer() -> Tracer: return _TRACER
