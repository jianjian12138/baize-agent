"""Session fork, tree checkpoints, rewind, and extractive compression."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from .config import load_config
from .llm import estimate_tokens


def _sessions_dir(cfg: dict | None = None) -> Path:
    return Path((cfg or load_config())["BAIZE_SESSIONS_DIR"])


def list_lineage(session_id: str, cfg: dict | None = None) -> list[dict]:
    p = _sessions_dir(cfg) / f"{session_id}.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
            if rec.get("kind") == "fork":
                out.append(rec)
        except json.JSONDecodeError:
            continue
    return out


def fork_session(session_id: str, at_turn: int | None = None, cfg: dict | None = None) -> str:
    cfg = cfg or load_config()
    src = _sessions_dir(cfg) / f"{session_id}.jsonl"
    if not src.exists():
        raise FileNotFoundError(f"Session {session_id} not found")
    lines = src.read_text(encoding="utf-8", errors="replace").splitlines()
    if at_turn is not None:
        lines = lines[: max(0, at_turn)]
    new_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    dst = _sessions_dir(cfg) / f"{new_id}.jsonl"
    dst.parent.mkdir(parents=True, exist_ok=True)
    fork_rec = json.dumps({"kind": "fork", "parent": session_id, "at": at_turn, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    dst.write_text("\n".join(lines + [fork_rec]) + "\n", encoding="utf-8")
    return new_id


def session_tokens(session_id: str, cfg: dict | None = None) -> int:
    p = _sessions_dir(cfg) / f"{session_id}.jsonl"
    if not p.exists():
        return 0
    total = 0
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
            if rec.get("kind") == "message":
                total += estimate_tokens(str(rec.get("message", {}).get("content", "")))
        except json.JSONDecodeError:
            continue
    return total


def compress_session(session_id: str, cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    p = _sessions_dir(cfg) / f"{session_id}.jsonl"
    if not p.exists():
        raise FileNotFoundError(f"Session {session_id} not found")
    msgs = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
            if rec.get("kind") == "message":
                msgs.append(rec["message"])
        except json.JSONDecodeError:
            continue
    before = sum(estimate_tokens(str(m.get("content", ""))) for m in msgs)
    compressed = []
    for m in msgs:
        c = str(m.get("content", ""))
        compressed.append({**m, "content": c[:400] + "..." if len(c) > 400 else c})
    after = sum(estimate_tokens(str(m.get("content", ""))) for m in compressed)
    return {
        "session_id": session_id,
        "before_tokens": before,
        "after_tokens": after,
        "summary": {"total_messages": len(msgs)},
    }


def record_checkpoint_node(session_id: str, label: str, cfg: dict | None = None) -> dict:
    p = _sessions_dir(cfg) / f"{session_id}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    rec = {"kind": "checkpoint", "id": uuid.uuid4().hex[:8], "label": label, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def list_checkpoint_nodes(session_id: str, cfg: dict | None = None) -> list[dict]:
    p = _sessions_dir(cfg) / f"{session_id}.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
            if rec.get("kind") == "checkpoint":
                out.append(rec)
        except json.JSONDecodeError:
            continue
    return out


def build_session_tree(cfg: dict | None = None) -> dict[str, list[str]]:
    d = _sessions_dir(cfg)
    tree: dict[str, list[str]] = {}
    if not d.exists():
        return tree
    for p in sorted(d.glob("*.jsonl")):
        sid = p.stem
        tree.setdefault(sid, [])
        for rec in list_lineage(sid, cfg):
            parent = rec.get("parent")
            if parent:
                tree.setdefault(parent, []).append(sid)
    return tree


def format_session_tree(cfg: dict | None = None) -> str:
    tree = build_session_tree(cfg)
    return "\n".join(f"{k} -> {v}" for k, v in sorted(tree.items())) or "(no sessions)"


def rewind_session(session_id: str, turns: int = 1, cfg: dict | None = None) -> int:
    p = _sessions_dir(cfg) / f"{session_id}.jsonl"
    if not p.exists():
        return 0
    recs = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            recs.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    user_indices = [i for i, r in enumerate(recs) if r.get("kind") == "message" and r.get("message", {}).get("role") == "user"]
    if not user_indices:
        p.write_text("", encoding="utf-8")
        return 0
    cut = user_indices[-turns] if turns <= len(user_indices) else 0
    kept = recs[:cut]
    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in kept) + ("\n" if kept else ""), encoding="utf-8")
    return len(recs) - len(kept)
