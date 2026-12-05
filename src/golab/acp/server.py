from __future__ import annotations

import asyncio
import logging
import uuid
from importlib.metadata import version
from pathlib import Path
from typing import Any

from acp import PROTOCOL_VERSION, Agent, InitializeResponse, NewSessionResponse, PromptResponse, run_agent
from acp.interfaces import Client
from acp.schema import AgentMessageChunk, Implementation, TextContentBlock

log = logging.getLogger("golab.acp")


def _prompt_text(blocks: list[Any]) -> str:
    return "\n".join(block.text for block in blocks if isinstance(block, TextContentBlock)).strip()


class GolabAgent(Agent):
    def __init__(self, node: str, db_path: Path) -> None:
        self.node = node
        self.db_path = db_path
        self._conn: Client | None = None
        self._sessions: set[str] = set()

    def on_connect(self, conn: Client) -> None:
        self._conn = conn

    async def initialize(self, protocol_version: int, **kwargs: Any) -> InitializeResponse:
        log.info("initialize: klient protokół %s", protocol_version)
        return InitializeResponse(
            protocol_version=min(protocol_version, PROTOCOL_VERSION),
            agent_info=Implementation(name="golab", title=f"GołąbAI – {self.node}", version=version("golab")),
        )

    async def new_session(self, cwd: str, **kwargs: Any) -> NewSessionResponse:
        session_id = uuid.uuid4().hex
        self._sessions.add(session_id)
        log.info("session/new %s (cwd=%s)", session_id, cwd)
        return NewSessionResponse(session_id=session_id)

    async def prompt(self, session_id: str, prompt: list[Any], **kwargs: Any) -> PromptResponse:
        reply = f"GołąbAI [{self.node}]: {_prompt_text(prompt)}"
        for piece in reply.split(" "):
            await self._say(session_id, piece + " ")
        return PromptResponse(stop_reason="end_turn")

    async def cancel(self, session_id: str, **kwargs: Any) -> None:
        log.info("session/cancel %s", session_id)

    async def _say(self, session_id: str, text: str) -> None:
        assert self._conn is not None
        await self._conn.session_update(
            session_id=session_id,
            update=AgentMessageChunk(content=TextContentBlock(text=text)),
        )


def serve(node: str, db_path: Path) -> None:
    log.info("GołąbAI ACP: węzeł=%s baza=%s", node, db_path)
    asyncio.run(run_agent(GolabAgent(node, db_path)))
