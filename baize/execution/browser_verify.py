"""Frontend static & CDP verification helpers."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .cdp_browser import CDPBrowserClient


@dataclass
class BrowserVerificationReport:
    ok: bool
    issues: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


def verify_frontend_code(root: str | Path) -> BrowserVerificationReport:
    p = Path(root)
    if not p.exists():
        return BrowserVerificationReport(False, [f"Path not found: {p}"])
    issues = []
    for html in p.rglob("*.html"):
        txt = html.read_text(encoding="utf-8", errors="replace")
        if "<script" in txt and "</script>" not in txt:
            issues.append(f"Unclosed <script> in {html}")
    return BrowserVerificationReport(len(issues) == 0, issues)


def verify_url_with_cdp(url: str, cfg: dict | None = None) -> BrowserVerificationReport:
    res = CDPBrowserClient(cfg).verify_url(url)
    return BrowserVerificationReport(res.ok, [res.error] if res.error else [], {"url": url, "title": res.title})
