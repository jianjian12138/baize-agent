"""Session token & USD cost ledger with hard budget breaker (SQLite WAL)."""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import load_config
from .runtime_ctx import open_sqlite


@dataclass(frozen=True)
class ModelRate:
    input_per_1m: float
    output_per_1m: float
    cached_per_1m: float = 0.0


_RATES: dict[str, ModelRate] = {
    "gpt-4o": ModelRate(2.5, 10.0, 1.25),
    "gpt-4o-mini": ModelRate(0.15, 0.60, 0.075),
    "claude-3-5-sonnet": ModelRate(3.0, 15.0, 0.30),
    "deepseek-chat": ModelRate(0.14, 0.28, 0.014),
    "gemini-2.5-pro": ModelRate(1.25, 10.0, 0.31),
}


def resolve_rate(model: str) -> ModelRate:
    m = (model or "").lower()
    for k, r in _RATES.items():
        if k in m:
            return r
    return ModelRate(1.0, 3.0, 0.25)


def estimate_usd(model: str, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> float:
    r = resolve_rate(model)
    return (max(0, input_tokens - cached_tokens) * r.input_per_1m + cached_tokens * r.cached_per_1m + output_tokens * r.output_per_1m) / 1_000_000.0


class BudgetExceededError(RuntimeError):
    pass


@dataclass
class BudgetStatus:
    session_id: str
    total_tokens: int
    total_usd: float
    max_tokens: int
    max_usd: float
    warn_ratio: float
    warning: bool
    exceeded: bool


class CostLedger:
    def __init__(self, db_path: str | Path | None = None, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        p = Path(db_path) if db_path else Path(self.cfg["BAIZE_PERSISTENCE_DIR"]) / "cost_ledger.sqlite3"
        self.db_path = p
        with open_sqlite(self.db_path) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS usage (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "session_id TEXT NOT NULL, model TEXT NOT NULL, input_tokens INT, "
                "output_tokens INT, cached_tokens INT, usd REAL, ts REAL)"
            )

    def record(self, session_id: str, model: str, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> float:
        usd = estimate_usd(model, input_tokens, output_tokens, cached_tokens)
        with open_sqlite(self.db_path) as conn:
            conn.execute(
                "INSERT INTO usage (session_id, model, input_tokens, output_tokens, cached_tokens, usd, ts) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, model, int(input_tokens), int(output_tokens), int(cached_tokens), usd, time.time()),
            )
        return usd

    def summary(self, session_id: str | None = None) -> dict[str, Any]:
        with open_sqlite(self.db_path) as conn:
            if session_id:
                row = conn.execute(
                    "SELECT COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0), COALESCE(SUM(usd),0.0) "
                    "FROM usage WHERE session_id=?", (session_id,)
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0), COALESCE(SUM(usd),0.0) FROM usage"
                ).fetchone()
        inp, out, usd = int(row[0]), int(row[1]), float(row[2])
        return {"session_id": session_id or "*", "input_tokens": inp, "output_tokens": out,
                "total_tokens": inp + out, "total_usd": round(usd, 6)}

    def check_budget(self, session_id: str) -> BudgetStatus:
        s = self.summary(session_id)
        max_tok = int(self.cfg.get("BAIZE_MAX_SESSION_TOKENS") or 0)
        max_usd = float(self.cfg.get("BAIZE_MAX_SESSION_USD") or 0)
        warn_r = float(self.cfg.get("BAIZE_BUDGET_WARN_RATIO") or 0.8)
        ex = (max_tok > 0 and s["total_tokens"] > max_tok) or (max_usd > 0 and s["total_usd"] > max_usd)
        warn = ex or (max_tok > 0 and s["total_tokens"] >= max_tok * warn_r) or (max_usd > 0 and s["total_usd"] >= max_usd * warn_r)
        return BudgetStatus(session_id, s["total_tokens"], s["total_usd"], max_tok, max_usd, warn_r, warn, ex)

    def reset_session(self, session_id: str) -> None:
        with open_sqlite(self.db_path) as conn:
            conn.execute("DELETE FROM usage WHERE session_id=?", (session_id,))


_LEDGER: CostLedger | None = None
def get_cost_ledger(cfg: dict | None = None) -> CostLedger:
    global _LEDGER
    if _LEDGER is None or cfg is not None:
        _LEDGER = CostLedger(cfg=cfg)
    return _LEDGER
