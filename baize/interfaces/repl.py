"""Interactive streaming terminal REPL with slash commands."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from ..core.agent import Agent, Session
from ..core.config import load_config
from ..core.llm import LLMClient
from ..core.sessions import fork_session, rewind_session
from .ui import run_setup_wizard


class BaizeREPL:
    def __init__(self, cfg: dict | None = None, session_id: str | None = None) -> None:
        self.cfg = cfg or load_config()
        self.session = Session(session_id=session_id, cfg=self.cfg)
        self.client = LLMClient(cfg=self.cfg)

    def handle_slash(self, cmd: str) -> str | None:
        parts = cmd.strip().split()
        op = parts[0].lower()
        if op == "/help":
            return "Commands: /help /reset /resume <id> /fork [turn] /rewind [n] /model <name> /setup /status /exit"
        if op in ("/exit", "/quit"):
            return "__EXIT__"
        if op == "/reset":
            self.session = Session(cfg=self.cfg)
            return f"New session: {self.session.id}"
        if op == "/resume" and len(parts) > 1:
            self.session = Session(session_id=parts[1], cfg=self.cfg)
            return f"Resumed: {self.session.id} ({len(self.session.messages)} msgs)"
        if op == "/fork":
            turn = int(parts[1]) if len(parts) > 1 else None
            nid = fork_session(self.session.id, at_turn=turn, cfg=self.cfg)
            self.session = Session(session_id=nid, cfg=self.cfg)
            return f"Forked to {nid}"
        if op == "/rewind":
            n = int(parts[1]) if len(parts) > 1 else 1
            dropped = rewind_session(self.session.id, turns=n, cfg=self.cfg)
            self.session = Session(session_id=self.session.id, cfg=self.cfg)
            return f"Rewound {dropped} record(s)"
        if op == "/model" and len(parts) > 1:
            self.cfg["BAIZE_MODEL_NAME"] = parts[1]
            self.client = LLMClient(cfg=self.cfg)
            return f"Switched model to {parts[1]}"
        if op == "/setup":
            updates = run_setup_wizard(self.cfg)
            self.cfg.update(updates)
            self.client = LLMClient(cfg=self.cfg)
            return "Configuration updated."
        if op == "/status":
            return f"session={self.session.id} msgs={len(self.session.messages)} configured={self.client.configured()}"
        return f"Unknown command: {op}"

    def execute_goal(self, goal: str) -> str:
        try:
            ag = Agent(cfg=self.cfg, client=self.client, session=self.session)
            res = ag.run(goal)
            return res.final_text
        except KeyboardInterrupt:
            return "[interrupted]"
        except Exception as e:
            return f"Error: {e}"

    def run(self) -> int:
        print(f"Baize REPL (session={self.session.id}). Type /help or /exit.")
        ctrl_c = 0
        while True:
            try:
                line = input("baize> ")
                ctrl_c = 0
            except EOFError:
                break
            except KeyboardInterrupt:
                ctrl_c += 1
                if ctrl_c >= 2:
                    break
                print("\n(Press Ctrl-C again or /exit to quit)")
                continue
            s = line.strip()
            if not s:
                continue
            if s.startswith("/"):
                out = self.handle_slash(s)
                if out == "__EXIT__":
                    break
                print(out)
            else:
                print(self.execute_goal(s))
        return 0


def run_repl(cfg: dict | None = None, session_id: str | None = None) -> int:
    return BaizeREPL(cfg=cfg, session_id=session_id).run()
