"""SSRF-safe public doc URL crawler & HTML-to-Markdown parser."""
from __future__ import annotations

import ipaddress
import socket
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Any


def validate_public_http_url(url: str) -> tuple[bool, str]:
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return False, "Only http/https URLs with hostname are allowed"
    try:
        ip = ipaddress.ip_address(socket.gethostbyname(u.hostname))
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False, f"Blocked non-public IP {ip}"
    except Exception:
        return False, f"Cannot resolve {u.hostname}"
    return True, ""


class DocHTMLToMarkdownParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._skip = False

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("script", "style"):
            self._skip = True
        elif tag in ("h1", "h2", "h3"):
            self._parts.append("\n" + "#" * int(tag[1]) + " ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self._skip = False
        elif tag in ("p", "div", "li", "h1", "h2", "h3", "br"):
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._parts.append(data)

    def markdown(self) -> str:
        return "".join(self._parts).strip()


def fetch_and_parse_doc_url(url: str, timeout: float = 10.0) -> dict[str, Any]:
    ok, err = validate_public_http_url(url)
    if not ok:
        return {"ok": False, "error": err}
    with urllib.request.urlopen(url, timeout=timeout) as r:
        html = r.read().decode("utf-8", errors="replace")
    p = DocHTMLToMarkdownParser()
    p.feed(html)
    return {"ok": True, "url": url, "markdown": p.markdown()}


class DocCrawlerRegistry:
    def __init__(self) -> None:
        self._cache: dict[str, str] = {}

    def fetch(self, url: str) -> dict[str, Any]:
        if url in self._cache:
            return {"ok": True, "url": url, "markdown": self._cache[url], "cached": True}
        res = fetch_and_parse_doc_url(url)
        if res.get("ok"):
            self._cache[url] = res["markdown"]
        return res
