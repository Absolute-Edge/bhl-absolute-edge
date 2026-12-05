from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from importlib.metadata import version
from pathlib import Path
from typing import Any

from acp import (
    PROTOCOL_VERSION,
    Agent,
    InitializeResponse,
    NewSessionResponse,
    PromptResponse,
    run_agent,
)
from acp.interfaces import Client
from acp.schema import (
    AgentMessageChunk,
    AllowedOutcome,
    ContentToolCallContent,
    Implementation,
    PermissionOption,
    TextContentBlock,
    ToolCallProgress,
    ToolCallStart,
    ToolCallUpdate,
)

from golab.acp.loop import ALLOW, CANCELLED, REJECT, run_turn
from golab.acp.tools import Approval, Tool, ToolContext, operator_name, tools_for
from golab.audit.blackbox import BlackBox
from golab.events.store import EventStore
from golab.llm.client import LLM, LLMUnavailable, llm_from_env
from golab.schemas import ToolResult

log = logging.getLogger("golab.acp")

HISTORY_MESSAGES = 8


def _prompt_text(blocks: list[Any]) -> str:
    return "\n".join(block.text for block in blocks if isinstance(block, TextContentBlock)).strip()


def _text(text: str) -> ContentToolCallContent:
    return ContentToolCallContent(type="content", content=TextContentBlock(type="text", text=text))


class _AcpEmitter:
    """Wołany z wątku tury: przekazuje zdarzenia narzędzi do pętli asyncio, w której żyje połączenie ACP."""

    def __init__(self, agent: GolabAgent, session_id: str, loop: asyncio.AbstractEventLoop) -> None:
        self._agent, self._session, self._loop = agent, session_id, loop

    def _send(self, update: Any) -> None:
        asyncio.run_coroutine_threadsafe(self._agent._update(self._session, update), self._loop).result()

    def request_permission(self, call_id: str, approval: Approval) -> str:
        return asyncio.run_coroutine_threadsafe(self._agent._ask(self._session, call_id, approval), self._loop).result()

    def tool_started(self, call_id: str, tool: Tool | None, name: str, args: dict[str, Any]) -> None:
        shown = ", ".join(f"{k}={v}" for k, v in args.items())
        self._send(
            ToolCallStart(
                session_update="tool_call",
                tool_call_id=call_id,
                title=f"{name}({shown})",
                kind=tool.kind if tool else "other",
                status="in_progress",
                raw_input=args,
            )
        )

    def tool_finished(self, call_id: str, result: ToolResult | None, error: str | None) -> None:
        self._send(
            ToolCallProgress(
                session_update="tool_call_update",
                tool_call_id=call_id,
                status="failed" if error is not None else "completed",
                content=[_text(error if error is not None else result.summary)],
                raw_output={"error": error} if error is not None else json.loads(result.model_dump_json()),
            )
        )


class GolabAgent(Agent):
    def __init__(self, node: str, db_path: Path, llm: LLM | None = None, operator: str | None = None) -> None:
        self.node = node
        self.db_path = db_path
        self.operator = operator or operator_name()
        self.tools = tools_for(node)
        self._llm = llm
        self._conn: Client | None = None
        self._sessions: dict[str, Path] = {}
        self._history: dict[str, list[dict[str, Any]]] = {}
        self._cancel: dict[str, threading.Event] = {}

    def on_connect(self, conn: Client) -> None:
        self._conn = conn

    @property
    def llm(self) -> LLM:
        if self._llm is None:
            self._llm = llm_from_env()
            log.info("LLM: %s", self._llm.model)
        return self._llm

    async def initialize(self, protocol_version: int, **kwargs: Any) -> InitializeResponse:
        log.info("initialize: klient protokół %s", protocol_version)
        return InitializeResponse(
            protocol_version=min(protocol_version, PROTOCOL_VERSION),
            agent_info=Implementation(name="golab", title=f"GołąbAI – {self.node}", version=version("golab")),
        )

    async def new_session(self, cwd: str, **kwargs: Any) -> NewSessionResponse:
        session_id = uuid.uuid4().hex
        self._sessions[session_id] = Path(cwd)
        self._history[session_id] = []
        log.info("session/new %s (cwd=%s)", session_id, cwd)
        return NewSessionResponse(session_id=session_id)

    async def prompt(self, session_id: str, prompt: list[Any], **kwargs: Any) -> PromptResponse:
        text = _prompt_text(prompt)
        cancelled = self._cancel[session_id] = threading.Event()
        emitter = _AcpEmitter(self, session_id, asyncio.get_running_loop())
        try:
            turn = await asyncio.to_thread(self._turn, session_id, text, emitter, cancelled)
        except LLMUnavailable as exc:
            log.error("LLM niedostępny: %s", exc)
            await self._say(session_id, f"⚠ {exc}")
            return PromptResponse(stop_reason="end_turn")
        except Exception as exc:
            log.exception("tura padła")
            await self._say(session_id, f"⚠ Błąd agenta: {type(exc).__name__}: {exc}. Sesja działa dalej, spróbuj ponownie.")
            return PromptResponse(stop_reason="end_turn")
        if turn.stop_reason == "cancelled":
            return PromptResponse(stop_reason="cancelled")
        history = self._history.setdefault(session_id, [])
        # Bez stopki ze źródłami: model kopiował ją potem do własnych odpowiedzi.
        history += [{"role": "user", "content": text}, {"role": "assistant", "content": turn.reply}]
        del history[:-HISTORY_MESSAGES]
        await self._say(session_id, turn.text)
        return PromptResponse(stop_reason="end_turn")

    def _turn(self, session_id: str, text: str, emitter: _AcpEmitter, cancelled: threading.Event):
        # sqlite3 wiąże połączenie z wątkiem, więc bazę otwieramy w wątku tury, nie w pętli asyncio.
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        store = EventStore(self.db_path, self.node)
        box = BlackBox(self.db_path, self.node)
        try:
            root = self._sessions.get(session_id) or Path.cwd()
            ctx = ToolContext(store=store, node=self.node, root=root, operator=self.operator)
            history = list(self._history.get(session_id, []))
            return run_turn(self.llm, self.tools, ctx, box, session_id, history, text, emitter, cancelled)
        finally:
            box.close()
            store.close()

    async def cancel(self, session_id: str, **kwargs: Any) -> None:
        log.info("session/cancel %s", session_id)
        if event := self._cancel.get(session_id):
            event.set()

    async def _update(self, session_id: str, update: Any) -> None:
        assert self._conn is not None
        await self._conn.session_update(session_id=session_id, update=update)

    async def _ask(self, session_id: str, call_id: str, approval: Approval) -> str:
        assert self._conn is not None
        response = await self._conn.request_permission(
            session_id=session_id,
            tool_call=ToolCallUpdate(tool_call_id=call_id, title=approval.title, content=[_text(approval.text)]),
            options=[
                PermissionOption(option_id=ALLOW, name=approval.allow_label, kind="allow_once"),
                PermissionOption(option_id=REJECT, name=approval.reject_label, kind="reject_once"),
            ],
        )
        outcome = response.outcome
        if isinstance(outcome, AllowedOutcome) and outcome.option_id in (ALLOW, REJECT):
            return outcome.option_id
        return CANCELLED

    async def _say(self, session_id: str, text: str) -> None:
        await self._update(session_id, AgentMessageChunk(session_update="agent_message_chunk", content=TextContentBlock(type="text", text=text)))


def serve(node: str, db_path: Path, operator: str | None = None) -> None:
    agent = GolabAgent(node, db_path, operator=operator)
    log.info("GołąbAI ACP: węzeł=%s baza=%s operator=%s", node, db_path, agent.operator)
    asyncio.run(run_agent(agent))
