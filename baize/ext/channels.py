"""Bidirectional IM webhook gateway (Feishu, DingTalk, Telegram, Slack)."""
from __future__ import annotations

from typing import Any
from ..core.config import load_config


class ChannelGateway:
    def __init__(self, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        raw = str(self.cfg.get("BAIZE_CHANNEL_ALLOWLIST", "")).strip()
        self.allowlist = {x.strip() for x in raw.split(",") if x.strip()}

    def handle_webhook(self, channel: str, payload: dict[str, Any]) -> dict[str, Any]:
        sender = str(payload.get("sender_id") or payload.get("user") or "")
        if self.allowlist and sender not in self.allowlist:
            return {"ok": False, "error": f"sender {sender!r} not in allowlist"}
        text = str(payload.get("text") or payload.get("content") or "")
        return {"ok": True, "channel": channel, "sender": sender, "reply": f"[{channel}] received: {text[:200]}"}


_GW = ChannelGateway()
def get_channel_gateway(cfg: dict | None = None) -> ChannelGateway: return _GW
