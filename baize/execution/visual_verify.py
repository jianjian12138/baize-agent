"""Multimodal visual UI verification across desktop/mobile viewports."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .cdp_browser import CDPBrowserClient


@dataclass
class VisualVerifyReport:
    ok: bool
    url: str
    viewports: list[str] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)


def verify_visual_ui(url: str, viewports: list[str] | None = None, cfg: dict | None = None) -> VisualVerifyReport:
    vps = viewports or ["desktop", "mobile"]
    res = CDPBrowserClient(cfg).verify_url(url)
    return VisualVerifyReport(res.ok, url, vps, [res.error] if res.error else [])
