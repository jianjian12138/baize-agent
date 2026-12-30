"""Zero-dependency + Rust-native-accelerated workspace grep and glob search."""
from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path

from .. import _native

SKIP_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache", "dist", "build"})


def find_workspace_files(root: str | Path, pattern: str = "*", max_files: int = 2000) -> list[str]:
    r = Path(root).resolve()
    out: list[str] = []
    for cur, dirs, files in os.walk(r):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for fn in sorted(files):
            rel = str((Path(cur) / fn).relative_to(r)).replace("\\", "/")
            if fnmatch.fnmatch(fn, pattern) or fnmatch.fnmatch(rel, pattern):
                out.append(rel)
                if len(out) >= max_files:
                    return out
    return out


def grep_workspace(root: str | Path, pattern: str, *, regex: bool = False,
                   case_insensitive: bool = False, max_hits: int = 200) -> list[str]:
    r = Path(root).resolve()
    if not pattern:
        return []
    if not regex:
        native = _native.native_grep(r, pattern, case_insensitive=case_insensitive, max_hits=max_hits)
        if native is not None:
            return native
    flags = re.IGNORECASE if case_insensitive else 0
    rx = re.compile(pattern if regex else re.escape(pattern), flags)
    hits: list[str] = []
    for rel in find_workspace_files(r, "*", max_files=5000):
        p = r / rel
        try:
            if p.stat().st_size > 2 * 1024 * 1024:
                continue
            raw = p.read_bytes()
            if b"\x00" in raw:
                continue
            for i, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{rel}:{i}:{line[:200]}")
                    if len(hits) >= max_hits:
                        return hits
        except OSError:
            continue
    return hits
