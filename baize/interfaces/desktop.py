"""Baize Desktop Studio asset loader and launcher."""
from __future__ import annotations

from pathlib import Path
from typing import Any

STUDIO_DIR = Path(__file__).resolve().parent / "studio"


def read_studio_asset(name: str) -> bytes | None:
    p = (STUDIO_DIR / name).resolve()
    if STUDIO_DIR.resolve() not in p.parents or not p.is_file():
        return None
    return p.read_bytes()


def render_desktop_studio() -> str:
    data = read_studio_asset("index.html")
    return data.decode("utf-8", errors="replace") if data else "<h1>Baize Studio</h1>"


def launch_desktop(url: str = "http://127.0.0.1:8787") -> dict[str, Any]:
    try:
        import webview  # type: ignore  # optional
        webview.create_window("Baize Studio", url)
        webview.start()
        return {"ok": True, "backend": "pywebview"}
    except ImportError:
        import webbrowser
        webbrowser.open(url)
        return {"ok": True, "backend": "browser", "url": url}
