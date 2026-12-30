"""Contextvars execution isolation, optimistic file-read tracker, atomic writes, and SQLite DB helper."""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import os
import sqlite3
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator


@dataclass(frozen=True)
class ExecutionContext:
    workspace: Path | None = None
    session_id: str = ""
    tenant_id: str = ""
    sandbox_mode: str = ""
    on_tool_output: Callable[[str, str], None] | None = None


_CTX_VAR: contextvars.ContextVar[ExecutionContext] = contextvars.ContextVar(
    "baize_exec_ctx", default=ExecutionContext()
)


def get_execution_context() -> ExecutionContext:
    return _CTX_VAR.get()


@contextlib.contextmanager
def execution_context(
    *,
    workspace: str | Path | None = None,
    session_id: str | None = None,
    tenant_id: str | None = None,
    sandbox_mode: str | None = None,
    on_tool_output: Callable[[str, str], None] | None = None,
) -> Iterator[ExecutionContext]:
    cur = _CTX_VAR.get()
    nxt = ExecutionContext(
        workspace=Path(workspace).resolve() if workspace is not None else cur.workspace,
        session_id=session_id if session_id is not None else cur.session_id,
        tenant_id=tenant_id if tenant_id is not None else cur.tenant_id,
        sandbox_mode=sandbox_mode if sandbox_mode is not None else cur.sandbox_mode,
        on_tool_output=on_tool_output if on_tool_output is not None else cur.on_tool_output,
    )
    tok = _CTX_VAR.set(nxt)
    try:
        yield nxt
    finally:
        _CTX_VAR.reset(tok)


def current_workspace(fallback: Path) -> Path:
    return _CTX_VAR.get().workspace or fallback


def current_session_id() -> str:
    return _CTX_VAR.get().session_id


def emit_tool_output(tool_name: str, chunk: str) -> None:
    cb = _CTX_VAR.get().on_tool_output
    if cb is not None and chunk:
        try:
            cb(tool_name, chunk)
        except Exception:
            pass


@dataclass(frozen=True)
class FileReadSnapshot:
    path: str
    mtime_ns: int
    size: int
    sha256: str
    read_at: float


class FileReadTracker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._reads: dict[str, FileReadSnapshot] = {}

    @staticmethod
    def _stat_and_hash(path: Path) -> tuple[int, int, str] | None:
        try:
            st = path.stat()
            return st.st_mtime_ns, st.st_size, hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            return None

    def record_read(self, path: str | Path) -> FileReadSnapshot | None:
        p = Path(path).resolve()
        info = self._stat_and_hash(p)
        if info is None:
            return None
        snap = FileReadSnapshot(str(p), info[0], info[1], info[2], time.monotonic())
        with self._lock:
            self._reads[str(p)] = snap
        return snap

    def get_snapshot(self, path: str | Path) -> FileReadSnapshot | None:
        with self._lock:
            return self._reads.get(str(Path(path).resolve()))

    def verify_fresh(self, path: str | Path, *, require_read: bool = False) -> tuple[bool, str]:
        p = Path(path).resolve()
        key = str(p)
        with self._lock:
            snap = self._reads.get(key)
        if snap is None:
            return (False, f"File {p} must be read via read_file before editing.") if (require_read and p.exists()) else (True, "")
        info = self._stat_and_hash(p)
        if info is None:
            return (False, f"File {p} no longer exists on disk since last read.") if p.exists() else (True, "")
        if info[0] != snap.mtime_ns or info[1] != snap.size or info[2] != snap.sha256:
            return False, f"File {p} changed on disk since last read (stale read); re-read before editing."
        return True, ""

    def clear(self, path: str | Path | None = None) -> None:
        with self._lock:
            if path is None:
                self._reads.clear()
            else:
                self._reads.pop(str(Path(path).resolve()), None)


_TRACKER = FileReadTracker()


def get_file_read_tracker() -> FileReadTracker:
    return _TRACKER


def atomic_write_bytes(path: str | Path, data: bytes) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, str(p))
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_text(path: str | Path, text: str, encoding: str = "utf-8") -> None:
    atomic_write_bytes(path, text.encode(encoding))


@contextlib.contextmanager
def open_sqlite(db_path: str | Path, timeout: float = 10.0) -> Iterator[sqlite3.Connection]:
    """Safe SQLite context manager that commits/rolls back AND always closes the connection."""
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=timeout)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    try:
        with conn:
            yield conn
    finally:
        conn.close()
