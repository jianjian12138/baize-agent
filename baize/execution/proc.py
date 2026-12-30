"""Subprocess runner with process-tree kill, timeout enforcement, and live streaming."""
from __future__ import annotations

import os
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..core.runtime_ctx import emit_tool_output

_INTERACTIVE_PATTERNS = ("password:", "passphrase", "[y/n]", "(y/n)", "continue?", "overwrite?")


def detect_interactive_prompt(text: str) -> str | None:
    low = (text or "").lower()
    for pat in _INTERACTIVE_PATTERNS:
        if pat in low:
            return pat
    return None


def get_safe_auto_answer(prompt: str) -> str:
    low = (prompt or "").lower()
    return "n\n" if ("y/n" in low or "overwrite" in low) else "\n"


@dataclass
class Completed:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    duration_ms: float = 0.0


def kill_tree(pid: int) -> None:
    if pid <= 0:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=5)
        else:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
    except Exception:
        try:
            os.kill(pid, signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM)
        except Exception:
            pass


def run(cmd: str | list[str], *, cwd: str | Path | None = None, timeout: float = 60.0,
        shell: bool = False, env: dict[str, str] | None = None,
        stdin_text: str | None = None, on_chunk: Callable[[str], None] | None = None,
        tool_name: str = "bash") -> Completed:
    t0 = time.perf_counter()
    kw: dict = {"cwd": str(cwd) if cwd else None, "shell": shell, "env": env,
                "stdin": subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                "stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": True,
                "encoding": "utf-8", "errors": "replace"}
    if os.name != "nt":
        kw["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kw)
    try:
        out, err = proc.communicate(input=stdin_text, timeout=timeout)
        if out:
            (on_chunk or (lambda c: emit_tool_output(tool_name, c)))(out)
        return Completed(proc.returncode or 0, out or "", err or "", False, (time.perf_counter() - t0) * 1000.0)
    except subprocess.TimeoutExpired:
        kill_tree(proc.pid)
        try:
            out, err = proc.communicate(timeout=2)
        except Exception:
            out, err = "", ""
        return Completed(-1, out or "", (err or "") + f"\n[timed out after {timeout}s]", True, (time.perf_counter() - t0) * 1000.0)
