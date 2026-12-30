"""Background process manager for long-running dev servers and watchers."""
from __future__ import annotations

import os
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .proc import kill_tree


@dataclass
class BackgroundProcess:
    id: str
    command: str
    cwd: str
    proc: subprocess.Popen
    started_at: float = field(default_factory=time.time)
    output_lines: list[str] = field(default_factory=list)


class BackgroundProcessManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._procs: dict[str, BackgroundProcess] = {}

    def start(self, command: str, cwd: str | Path | None = None) -> str:
        pid_key = uuid.uuid4().hex[:8]
        p = subprocess.Popen(
            command, shell=True, cwd=str(cwd) if cwd else None,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            **({} if os.name == "nt" else {"start_new_session": True}),
        )
        bp = BackgroundProcess(pid_key, command, str(cwd or "."), p)
        with self._lock:
            self._procs[pid_key] = bp

        def _reader() -> None:
            if p.stdout:
                for line in p.stdout:
                    with self._lock:
                        bp.output_lines.append(line)
                        if len(bp.output_lines) > 2000:
                            bp.output_lines = bp.output_lines[-1000:]

        threading.Thread(target=_reader, daemon=True).start()
        return pid_key

    def output(self, proc_id: str, tail: int = 100) -> dict[str, Any]:
        with self._lock:
            bp = self._procs.get(proc_id)
            if not bp:
                return {"ok": False, "error": f"unknown process {proc_id}"}
            rc = bp.proc.poll()
            return {"ok": True, "id": proc_id, "running": rc is None, "returncode": rc,
                    "output": "".join(bp.output_lines[-tail:])}

    def send_input(self, proc_id: str, text: str) -> bool:
        with self._lock:
            bp = self._procs.get(proc_id)
        if not bp or bp.proc.poll() is not None or not bp.proc.stdin:
            return False
        bp.proc.stdin.write(text)
        bp.proc.stdin.flush()
        return True

    def stop(self, proc_id: str) -> bool:
        with self._lock:
            bp = self._procs.pop(proc_id, None)
        if not bp:
            return False
        kill_tree(bp.proc.pid)
        return True

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [{"id": k, "command": v.command, "running": v.proc.poll() is None} for k, v in self._procs.items()]


_BG_MGR = BackgroundProcessManager()
def get_bg_manager() -> BackgroundProcessManager: return _BG_MGR
