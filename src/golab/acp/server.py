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
    RequestError,
    run_agent,
)
from acp.interfaces import Client
from acp.schema import (
    AgentMessageChunk,
    AgentPlanUpdate,
    AgentThoughtChunk,
    AllowedOutcome,
    ContentToolCallContent,
    Implementation,
    PermissionOption,
    PlanEntry,
    TextContentBlock,
    ToolCallProgress,
    ToolCallStart,
    ToolCallUpdate,
)

from golab.acp.base import GMINA
from golab.acp.bundles import wants_export
from golab.acp.loop import run_turn
from golab.acp.plan import ALLOW, CANCELLED, REJECT, Step, tool_title
from golab.acp.tools import Approval, Tool, ToolContext, operator_name, tools_for
from golab.audit.blackbox import BlackBox
from golab.events.store import EventStore
from golab.llm.client import LLM, LLMUnavailable, llm_from_env
from golab.schemas import ToolResult

log = logging.getLogger("golab.acp")

HISTORY_TURNS = 4
INTERRUPTED = "Przerwane przez operatora."


THINKING = "Liczę… Model działa na tym komputerze, bez internetu; na słabym sprzęcie odpowiedź może potrwać do minuty."


def _prompt_text(blocks: list[Any]) -> str:
    return "\n".join(block.text for block in blocks if isinstance(block, TextContentBlock)).strip()


def _text(text: str) -> ContentToolCallContent:
    return ContentToolCallContent(type="content", content=TextContentBlock(type="text", text=text))


def _ignore_result(task: asyncio.Future) -> None:
    if not task.cancelled() and (exc := task.exception()) is not None:
        log.info("tura przerwana przez operatora skończyła się błędem: %s", exc)


class _AcpEmitter:
    """Wołany z wątku tury: przekazuje zdarzenia narzędzi do pętli asyncio, w której żyje połączenie ACP."""

    def __init__(self, agent: GolabAgent, session_id: str, loop: asyncio.AbstractEventLoop) -> None:
        self._agent, self._session, self._loop = agent, session_id, loop
        self._open: set[str] = set()
        self._closed = False
        self._check_call: str | None = None

    def _run(self, coro: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result()

    # Stan sprawdzamy w pętli asyncio, nie w wątku tury: inaczej aktualizacja z porzuconej tury
    # mogłaby dojść do klienta już po odpowiedzi „cancelled”.
    async def _send(self, update: Any) -> None:
        if self._closed:
            return
        if isinstance(update, ToolCallStart):
            self._open.add(update.tool_call_id)
        elif isinstance(update, ToolCallProgress) and update.status in ("completed", "failed"):
            self._open.discard(update.tool_call_id)
        await self._agent._update(self._session, update)

    async def _ask(self, call_id: str, approval: Approval) -> str:
        if self._closed:
            return CANCELLED
        decision = await self._agent._ask(self._session, call_id, approval)
        if decision == ALLOW:
            await self._send(ToolCallProgress(session_update="tool_call_update", tool_call_id=call_id, status="in_progress"))
        return decision

    async def close(self) -> None:
        """Po session/cancel: domyka otwarte wywołania narzędzi i wycisza resztę tury."""
        self._closed = True
        for call_id in sorted(self._open):
            await self._agent._update(
                self._session,
                ToolCallProgress(session_update="tool_call_update", tool_call_id=call_id, status="failed", content=[_text(INTERRUPTED)]),
            )

    def request_permission(self, call_id: str, approval: Approval) -> str:
        return self._run(self._ask(call_id, approval))

    def plan(self, steps: list[Step]) -> None:
        entries = [PlanEntry(content=s.content, priority=s.priority, status=s.status) for s in steps]
        self._run(self._send(AgentPlanUpdate(session_update="plan", entries=entries)))
        # Air chowa listę kroków po turze, a wynik walidatora cytatów ma zostać w historii czatu: dublujemy go wpisem narzędzia.
        check = steps[-1]
        if check.status == "in_progress" and self._check_call is None:
            self._check_call = f"citations-{uuid.uuid4().hex[:8]}"
            start = ToolCallStart(
                session_update="tool_call", tool_call_id=self._check_call, title=check.content, kind="think", status="in_progress"
            )
            self._run(self._send(start))
        elif check.status == "completed" and self._check_call is not None:
            done = ToolCallProgress(session_update="tool_call_update", tool_call_id=self._check_call, status="completed", title=check.content)
            self._run(self._send(done))

    def tool_started(self, call_id: str, tool: Tool | None, name: str, args: dict[str, Any]) -> None:
        self._run(
            self._send(
                ToolCallStart(
                    session_update="tool_call",
                    tool_call_id=call_id,
                    title=tool_title(name, args),
                    kind=tool.kind if tool else "other",
                    status="in_progress",
                    raw_input=args,
                )
            )
        )

    def tool_finished(self, call_id: str, result: ToolResult | None, error: str | None) -> None:
        self._run(
            self._send(
                ToolCallProgress(
                    session_update="tool_call_update",
                    tool_call_id=call_id,
                    status="failed" if error is not None else "completed",
                    content=[_text(error if error is not None else result.summary)],
                    raw_output={"error": error} if error is not None else json.loads(result.model_dump_json()),
                )
            )
        )


class GolabAgent(Agent):
    def __init__(
        self, node: str, db_path: Path, llm: LLM | None = None, operator: str | None = None,
        keys_dir: Path | None = None, source: str | None = None,
    ) -> None:
        self.node = node
        self.db_path = db_path
        self.keys_dir, self.source = keys_dir, source
        self.operator = operator or operator_name()
        self.tools = tools_for(node)
        self._llm = llm
        self._conn: Client | None = None
        self._sessions: dict[str, Path] = {}
        self._warm_up: asyncio.Future | None = None
        self._history: dict[str, list[list[dict[str, Any]]]] = {}
        self._cancel: dict[str, asyncio.Event] = {}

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
        # Ładowanie modelu do RAM trwa na słabym sprzęcie kilkadziesiąt sekund: robimy to, zanim operator zada pytanie.
        if self._warm_up is None and (warm_up := getattr(self.llm, "warm_up", None)) is not None:
            self._warm_up = asyncio.ensure_future(asyncio.to_thread(warm_up))
        return InitializeResponse(
            protocol_version=min(protocol_version, PROTOCOL_VERSION),
            agent_info=Implementation(name="golab", title=f"GołąbAI – {self.node}", version=version("golab")),
        )

    async def new_session(self, cwd: str, mcp_servers: list[Any] | None = None, **kwargs: Any) -> NewSessionResponse:
        if mcp_servers:
            log.warning("session/new: pomijam %d serwer(y) MCP, agent ich nie obsługuje", len(mcp_servers))
        session_id = uuid.uuid4().hex
        self._sessions[session_id] = Path(cwd)
        self._history[session_id] = []
        log.info("session/new %s (cwd=%s)", session_id, cwd)
        return NewSessionResponse(session_id=session_id)

    async def prompt(self, session_id: str, prompt: list[Any], **kwargs: Any) -> PromptResponse:
        root = self._sessions.get(session_id)
        if root is None:
            raise RequestError.invalid_params({"session_id": session_id, "reason": "nieznana sesja"})
        text = _prompt_text(prompt)
        stop = self._cancel[session_id] = asyncio.Event()
        cancelled = threading.Event()
        emitter = _AcpEmitter(self, session_id, asyncio.get_running_loop())
        await self._update(session_id, AgentThoughtChunk(session_update="agent_thought_chunk", content=TextContentBlock(type="text", text=THINKING)))
        running = asyncio.ensure_future(asyncio.to_thread(self._turn, session_id, root, text, emitter, cancelled))
        stopped = asyncio.ensure_future(stop.wait())
        await asyncio.wait({running, stopped}, return_when=asyncio.FIRST_COMPLETED)
        stopped.cancel()
        if stop.is_set():
            # Wywołania Ollamy nie da się przerwać, więc nie czekamy na nie: wątek tury sam się zatrzyma
            # przed kolejnym krokiem, a jego wynik i aktualizacje przepadają.
            cancelled.set()
            running.add_done_callback(_ignore_result)
            await emitter.close()
            return PromptResponse(stop_reason="cancelled")
        try:
            turn = running.result()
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
        turns = self._history.setdefault(session_id, [])
        # Odpowiedź bez stopki ze źródłami: model kopiował ją potem do własnych odpowiedzi.
        turns.append(turn.history)
        del turns[:-HISTORY_TURNS]
        await self._say(session_id, turn.text)
        return PromptResponse(stop_reason=turn.stop_reason)

    def _turn(self, session_id: str, root: Path, text: str, emitter: _AcpEmitter, cancelled: threading.Event):
        # sqlite3 wiąże połączenie z wątkiem, więc bazę otwieramy w wątku tury, nie w pętli asyncio.
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        store = EventStore(self.db_path, self.node)
        box = BlackBox(self.db_path, self.node)
        try:
            ctx = ToolContext(
                store=store, node=self.node, root=root, operator=self.operator, box=box, keys_dir=self.keys_dir, source=self.source,
            )
            history = [m for t in self._history.get(session_id, []) for m in t]
            # Ta sama ścieżka co golab placowka (#221): podgląd, zgoda i zapis robi kod w jednym kroku, model tylko streszcza.
            forced = ("export_bundle", {}) if self.node != GMINA and "export_bundle" in self.tools and wants_export(text) else None
            return run_turn(
                self.llm, self.tools, ctx, box, session_id, history, text, emitter, cancelled, on_plan=emitter.plan, forced=forced,
            )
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
        # Air pokazuje w oknie zgody tylko tytuł, bez treści, a operator musi widzieć, co zatwierdza.
        await self._say(session_id, f"**{approval.title}**\n\n{approval.text}\n\n")
        response = await self._conn.request_permission(
            session_id=session_id,
            tool_call=ToolCallUpdate(tool_call_id=call_id, status="pending", title=approval.title, content=[_text(approval.text)]),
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


def serve(node: str, db_path: Path, operator: str | None = None, keys_dir: Path | None = None, source: str | None = None) -> None:
    agent = GolabAgent(node, db_path, operator=operator, keys_dir=keys_dir, source=source)
    log.info("GołąbAI ACP: węzeł=%s baza=%s operator=%s klucze=%s źródło=%s", node, db_path, agent.operator, keys_dir, source)
    asyncio.run(run_agent(agent))
