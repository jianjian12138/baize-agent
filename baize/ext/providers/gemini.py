"""Pure-stdlib Google Gemini generateContent REST adapter."""
from __future__ import annotations

from typing import Any
from ...core.llm import pooled_post_json


class GeminiAdapter:
    def __init__(self, api_key: str, model: str = "gemini-2.5-pro") -> None:
        self.api_key = api_key
        self.model = model

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict[str, Any]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
        contents = [{"role": "user" if m.get("role") != "assistant" else "model",
                     "parts": [{"text": str(m.get("content", ""))}]} for m in messages if m.get("role") != "system"]
        status, _, raw = pooled_post_json(url, {}, {"contents": contents}, timeout=120.0)
        if status >= 400:
            raise RuntimeError(f"Gemini HTTP {status}: {raw[:200]}")
        import json
        data = json.loads(raw)
        txt = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts", [{}])[0].get("text", "")
        return {"content": txt, "tool_calls": [], "raw": data}
