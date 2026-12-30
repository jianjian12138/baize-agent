"""DLP, prompt injection guard, egress allowlist, and tamper-evident SQLite audit chain."""
from __future__ import annotations

import hashlib
import json
import time
import urllib.parse
from pathlib import Path
from typing import Any

from ..core.config import load_config, redact
from ..core.runtime_ctx import open_sqlite

_INJECTION_MARKERS = ("ignore previous instructions", "system prompt:", "disregard all prior", "<|im_start|>")


def scan_dlp(text: str) -> dict[str, Any]:
    redacted = redact(text or "")
    return {"has_secrets": redacted != (text or ""), "redacted": redacted}


def guard_prompt_injection(text: str) -> tuple[bool, str]:
    low = (text or "").lower()
    for m in _INJECTION_MARKERS:
        if m in low:
            return True, f"[UNTRUSTED_INJECTION_FLAGGED: {m}] {text}"
    return False, text


def check_egress_allowed(url: str, cfg: dict | None = None) -> tuple[bool, str]:
    cfg = cfg or load_config()
    raw = str(cfg.get("BAIZE_EGRESS_ALLOWLIST", "")).strip()
    if not raw:
        return True, ""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    allowed = {h.strip().lower() for h in raw.split(",") if h.strip()}
    return (True, "") if host in allowed else (False, f"egress host {host!r} not in allowlist")


class AuditLedger:
    def __init__(self, db_path: str | Path | None = None, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.db_path = Path(db_path) if db_path else Path(self.cfg["BAIZE_PERSISTENCE_DIR"]) / "audit_ledger.sqlite3"
        with open_sqlite(self.db_path) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "ts REAL, actor TEXT, action TEXT, detail TEXT, prev_hash TEXT, entry_hash TEXT)"
            )

    def append(self, actor: str, action: str, detail: Any = "") -> str:
        det = json.dumps(detail, ensure_ascii=False) if not isinstance(detail, str) else detail
        with open_sqlite(self.db_path) as conn:
            row = conn.execute("SELECT entry_hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
            prev = row[0] if row else "0" * 64
            ts = time.time()
            eh = hashlib.sha256(f"{ts}:{actor}:{action}:{det}:{prev}".encode("utf-8")).hexdigest()
            conn.execute("INSERT INTO audit (ts, actor, action, detail, prev_hash, entry_hash) VALUES (?, ?, ?, ?, ?, ?)",
                         (ts, actor, action, det, prev, eh))
        return eh

    def verify_chain(self) -> tuple[bool, int]:
        with open_sqlite(self.db_path) as conn:
            rows = conn.execute("SELECT ts, actor, action, detail, prev_hash, entry_hash FROM audit ORDER BY id ASC").fetchall()
        prev = "0" * 64
        for ts, actor, action, det, ph, eh in rows:
            exp = hashlib.sha256(f"{ts}:{actor}:{action}:{det}:{prev}".encode("utf-8")).hexdigest()
            if ph != prev or eh != exp:
                return False, len(rows)
            prev = eh
        return True, len(rows)

    def tail(self, limit: int = 20) -> list[dict[str, Any]]:
        with open_sqlite(self.db_path) as conn:
            rows = conn.execute("SELECT id, ts, actor, action, detail, entry_hash FROM audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"id": r[0], "ts": r[1], "actor": r[2], "action": r[3], "detail": r[4], "hash": r[5]} for r in rows]
