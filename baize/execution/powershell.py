"""Windows PowerShell / pwsh integration and POSIX command translation."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import proc as proc_mod


def resolve_powershell_executable() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


def translate_posix_to_powershell(cmd: str) -> str:
    c = (cmd or "").strip()
    if c.startswith("ls "):
        return "Get-ChildItem " + c[3:]
    if c == "ls":
        return "Get-ChildItem"
    if c == "pwd":
        return "Get-Location"
    if c.startswith("cat "):
        return "Get-Content " + c[4:]
    return c


def build_powershell_invocation(cmd: str, exe: str | None = None) -> list[str]:
    ps = exe or resolve_powershell_executable() or "powershell"
    return [ps, "-NoProfile", "-NonInteractive", "-Command", translate_posix_to_powershell(cmd)]


class PersistentPowerShellSession:
    def __init__(self, cwd: str | Path | None = None) -> None:
        self.cwd = str(cwd) if cwd else None
        self.exe = resolve_powershell_executable()

    def run(self, cmd: str, timeout: float = 30.0) -> dict[str, Any]:
        if not self.exe:
            return {"returncode": 1, "stdout": "", "stderr": "PowerShell not found"}
        res = proc_mod.run(build_powershell_invocation(cmd, self.exe), cwd=self.cwd, timeout=timeout)
        return {"returncode": res.returncode, "stdout": res.stdout, "stderr": res.stderr, "timed_out": res.timed_out}

    def close(self) -> None:
        pass


_PS_SESSION: PersistentPowerShellSession | None = None
def get_persistent_session(cwd: str | Path | None = None) -> PersistentPowerShellSession:
    global _PS_SESSION
    if _PS_SESSION is None:
        _PS_SESSION = PersistentPowerShellSession(cwd=cwd)
    return _PS_SESSION


def kill_process_tree(pid: int) -> None:
    proc_mod.kill_tree(pid)


def detect_wsl2_status() -> dict[str, Any]:
    wsl = shutil.which("wsl")
    return {"available": bool(wsl), "executable": wsl or ""}


def get_powershell_status() -> dict[str, Any]:
    exe = resolve_powershell_executable()
    return {"available": bool(exe), "executable": exe or "", "os": os.name, "wsl2": detect_wsl2_status()}
