"""Append-only JSONL run ledger for deterministic orchestration audit."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from ..core.config import load_config


class RunLedger:
    def __init__(self, run_id: str | None = None, cfg: dict | None = None) -> None:
        self.cfg = cfg or load_config()
        self.run_id = run_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.dir = Path(self.cfg["BAIZE_PERSISTENCE_DIR"]) / "runs"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.file = self.dir / f"{self.run_id}.jsonl"

    def record(self, event: str, data: dict[str, Any] | None = None) -> None:
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "run_id": self.run_id, "event": event, **(data or {})}
        with self.file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def events(self) -> list[dict[str, Any]]:
        if not self.file.exists():
            return []
        return [json.loads(l) for l in self.file.read_text(encoding="utf-8").splitlines() if l.strip()]


def get_ledger(run_id: str | None = None, cfg: dict | None = None) -> RunLedger:
    return RunLedger(run_id=run_id, cfg=cfg)


def list_runs(cfg: dict | None = None) -> list[str]:
    d = Path((cfg or load_config())["BAIZE_PERSISTENCE_DIR"]) / "runs"
    return sorted(p.stem for p in d.glob("*.jsonl")) if d.is_dir() else []
