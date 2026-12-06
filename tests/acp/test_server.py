import asyncio
import json
import os
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from acp import PROTOCOL_VERSION, Client, RequestError, spawn_agent_process
from acp.schema import (
    AgentMessageChunk,
    AgentPlanUpdate,
    AllowedOutcome,
    DeniedOutcome,
    McpServerStdio,
    RequestPermissionResponse,
    TextContentBlock,
    ToolCallProgress,
    ToolCallStart,
)

from golab.acp.loop import MAX_STEPS
from golab.acp.plan import ANSWERED, CHECK_AHEAD, CHECKED, CHECKING, THINK_FIRST, THINK_NEXT, UNVERIFIED
from golab.acp.server import THINKING, GolabAgent, tool_title
from golab.llm.client import Reply, ScriptedLLM, ToolCall
from golab.sync.bundle import MAGIC
from golab.sync.crypto import generate_keys, trust

REPO = Path(__file__).resolve().parents[2]


class RecordingClient(Client):
    def __init__(self, choose: str = "allow") -> None:
        self.chunks: list[str] = []
        self.tool_calls: list[ToolCallStart] = []
        self.tool_updates: list[ToolCallProgress] = []
        self.permissions: list[tuple[Any, list[Any]]] = []
        self.plans: list[AgentPlanUpdate] = []
        self.choose = choose

    async def request_permission(self, session_id: str, tool_call: Any, options: list[Any], **kwargs: Any) -> RequestPermissionResponse:
        self.permissions.append((tool_call, options))
        return RequestPermissionResponse(outcome=AllowedOutcome(outcome="selected", option_id=self.choose))

    async def session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
        if isinstance(update, AgentMessageChunk) and isinstance(update.content, TextContentBlock):
            self.chunks.append(update.content.text)
        elif isinstance(update, ToolCallStart):
            self.tool_calls.append(update)
        elif isinstance(update, ToolCallProgress):
            self.tool_updates.append(update)
        elif isinstance(update, AgentPlanUpdate):
            self.plans.append(update)


async def _roundtrip(
    tmp_path, node: str, script: list[dict], text: str, client: RecordingClient | None = None, cwd: Path = REPO,
    extra: tuple[str, ...] = (),
) -> tuple[Any, str, RecordingClient]:
    script_path = tmp_path / "llm.json"
    script_path.write_text(json.dumps(script), encoding="utf-8")
    client = client or RecordingClient()
    args = ("-m", "golab.cli", "acp", "--node", node, "--db", str(tmp_path / "var" / f"{node}.db"), *extra)
    env = {**os.environ, "GOLAB_LLM_SCRIPT": str(script_path)}
    async with spawn_agent_process(client, sys.executable, *args, env=env, cwd=REPO) as (conn, _proc):
        init = await conn.initialize(protocol_version=PROTOCOL_VERSION)
        session = await conn.new_session(cwd=str(cwd), mcp_servers=[])
        result = await conn.prompt(session_id=session.session_id, prompt=[TextContentBlock(text=text)])
    return init, result.stop_reason, client


def test_forecast_question_calls_tools_over_stdio(tmp_path):
    script = [
        {"tool_calls": [{"name": "forecast_generators", "arguments": {}}]},
        {"content": "Najszybciej skończy się paliwo w AGR-P3: 3.75 h."},
    ]
    init, stop_reason, client = asyncio.run(_roundtrip(tmp_path, "gmina", script, "Które agregaty skończą się najszybciej?"))

    assert init.agent_info.title == "GołąbAI – gmina"
    assert stop_reason == "end_turn"
    assert [c.title for c in client.tool_calls] == ["Wczytuję Excel węzła", "Liczę, kiedy agregatom skończy się paliwo", CHECKING]
    assert [u.status for u in client.tool_updates] == ["completed", "completed", "completed"]
    assert client.tool_updates[-1].title in (CHECKED, UNVERIFIED)
    assert {c.tool_call_id for c in client.tool_calls} == {u.tool_call_id for u in client.tool_updates}
    forecast = client.tool_updates[1].raw_output
    assert [g["id"] for g in forecast["data"]["generators"]] == ["AGR-P3", "AGR-SZTAB", "AGR-DPS"]
    assert [g["hours_left"] for g in forecast["data"]["generators"]] == [3.75, 5.0, 6.0]

    reply = "".join(client.chunks)
    assert "3.75 h" in reply
    assert "Źródła:" in reply
    assert "data/gmina/agregaty.xlsx" in reply
    steps = [e.content for e in client.plans[-1].entries if e.content not in (THINK_FIRST, THINK_NEXT, ANSWERED)]
    assert steps == [c.title for c in client.tool_calls[:2]] + [client.tool_updates[-1].title]
    assert all(e.status == "completed" for e in client.plans[-1].entries)


def _station_root(tmp_path) -> Path:
    root = tmp_path / "stacja"
    for name in ("config/profiles", "data/stacja_orlik"):
        shutil.copytree(REPO / name, root / name)
    return root


EXPORT_SCRIPT = [
    {"tool_calls": [{"name": "export_bundle", "arguments": {}}]},
    {"content": "Gotowe."},
]


def test_export_asks_owner_over_stdio(tmp_path):
    root = _station_root(tmp_path)
    _, stop_reason, client = asyncio.run(
        _roundtrip(tmp_path, "stacja-orlik", EXPORT_SCRIPT, "wyślij pakiet do gminy", cwd=root)
    )

    assert stop_reason == "end_turn"
    (tool_call, options), = client.permissions
    assert tool_call.tool_call_id == client.tool_calls[1].tool_call_id
    assert tool_call.status == "pending"
    assert "cena_on" in tool_call.content[0].content.text.split("Zostają w placówce")[1]
    assert [o.kind for o in options] == ["allow_once", "reject_once"]
    card, *_, answer = client.chunks
    assert card == f"**{tool_call.title}**\n\n{tool_call.content[0].content.text}\n\n"
    assert answer.startswith("Gotowe.")
    assert [u.status for u in client.tool_updates] == ["completed", "in_progress", "completed", "completed"]
    assert len(list((root / "var/outbox").glob("*.golab"))) == 1


def test_refused_export_writes_nothing_over_stdio(tmp_path):
    root = _station_root(tmp_path)
    _, stop_reason, client = asyncio.run(
        _roundtrip(tmp_path, "stacja-orlik", EXPORT_SCRIPT, "wyślij pakiet", RecordingClient("reject"), cwd=root,
                   extra=("--operator", "właściciel stacji"))
    )

    assert stop_reason == "end_turn"
    assert "Brak zgody na eksport (właściciel stacji)" in client.tool_updates[1].content[0].content.text
    assert not (root / "var/outbox").exists()
    assert "Gotowe." in "".join(client.chunks)


def test_export_signs_with_keys_from_session_cwd_over_stdio(tmp_path):
    # Proces agenta startuje w repo, a klucze leżą w katalogu sesji Air.
    root = _station_root(tmp_path)
    generate_keys("stacja-orlik", root / "var/keys")
    trust("gmina", generate_keys("gmina", tmp_path / "gmina").public, root / "var/keys/trusted.json")
    _, stop_reason, client = asyncio.run(
        _roundtrip(tmp_path, "stacja-orlik", EXPORT_SCRIPT, "wyślij pakiet do gminy", cwd=root)
    )

    assert stop_reason == "end_turn"
    (tool_call, _), = client.permissions
    assert "Podpisany kluczem stacja-orlik i zaszyfrowany dla gmina" in tool_call.content[0].content.text
    (bundle,) = (root / "var/outbox").glob("*.golab")
    assert bundle.read_bytes().startswith(MAGIC)


class BlockingLLM:
    """Pierwsze wywołanie czeka na `release`, jak Ollama licząca odpowiedź; potem prosi o narzędzie."""

    model = "blocking"

    def __init__(self) -> None:
        self.entered, self.release = threading.Event(), threading.Event()

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> Reply:
        self.entered.set()
        self.release.wait(5)
        return Reply(content="", tool_calls=[ToolCall("fuel_ledger", {})])


class InProcessClient(RecordingClient):
    def __init__(self, agent: GolabAgent | None = None) -> None:
        super().__init__()
        self.agent = agent
        self.updates: list[Any] = []

    async def session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
        self.updates.append(update)
        await super().session_update(session_id, update)

    async def request_permission(self, session_id: str, tool_call: Any, options: list[Any], **kwargs: Any) -> RequestPermissionResponse:
        # Operator klika „Stop” przy otwartym oknie zgody: klient wysyła cancel i zamyka okno.
        self.permissions.append((tool_call, options))
        await self.agent.cancel(session_id)
        return RequestPermissionResponse(outcome=DeniedOutcome(outcome="cancelled"))


async def _prompt(agent: GolabAgent, client: InProcessClient, cwd: Path, text: str):
    agent.on_connect(client)
    session = await agent.new_session(cwd=str(cwd))
    return session.session_id, asyncio.ensure_future(agent.prompt(session.session_id, [TextContentBlock(type="text", text=text)]))


def test_cancel_during_llm_call_returns_without_waiting_for_model(tmp_path):
    async def scenario():
        llm, client = BlockingLLM(), InProcessClient()
        agent = GolabAgent("gmina", tmp_path / "gmina.db", llm=llm)
        session_id, prompt = await _prompt(agent, client, tmp_path, "ewidencja")
        await asyncio.to_thread(llm.entered.wait, 5)
        await agent.cancel(session_id)
        stop_reason = (await asyncio.wait_for(prompt, 1)).stop_reason
        llm.release.set()
        await asyncio.get_running_loop().shutdown_default_executor()
        return stop_reason, client

    stop_reason, client = asyncio.run(scenario())

    assert stop_reason == "cancelled"
    thinking, plan = client.updates
    assert thinking.content.text == THINKING
    assert [(e.content, e.status) for e in plan.entries] == [(THINK_FIRST, "in_progress"), (CHECK_AHEAD, "pending")]


def test_cancel_at_permission_closes_open_tool_call(tmp_path):
    root = _station_root(tmp_path)
    llm = ScriptedLLM([Reply(content="", tool_calls=[ToolCall("export_bundle", {})]), Reply(content="Gotowe.")])

    async def scenario():
        agent = GolabAgent("stacja-orlik", tmp_path / "stacja.db", llm=llm)
        client = InProcessClient(agent)
        _, prompt = await _prompt(agent, client, root, "wyślij pakiet")
        stop_reason = (await asyncio.wait_for(prompt, 5)).stop_reason
        await asyncio.get_running_loop().shutdown_default_executor()
        return stop_reason, client

    stop_reason, client = asyncio.run(scenario())

    assert stop_reason == "cancelled"
    (tool_call, _), = client.permissions
    assert tool_call.status == "pending"
    export = client.tool_calls[-1].tool_call_id
    assert [(u.tool_call_id, u.status) for u in client.tool_updates][-1] == (export, "failed")
    assert client.tool_updates[-1].content[0].content.text == "Przerwane przez operatora."
    assert sum(u.tool_call_id == export for u in client.tool_updates) == 1
    assert client.chunks == [f"**{tool_call.title}**\n\n{tool_call.content[0].content.text}\n\n"]
    assert not (root / "var/outbox").exists()


def test_unknown_session_is_invalid_params_over_stdio(tmp_path):
    script_path = tmp_path / "llm.json"
    script_path.write_text(json.dumps([{"content": "Nie powinienem odpowiedzieć."}]), encoding="utf-8")
    args = ("-m", "golab.cli", "acp", "--node", "gmina", "--db", str(tmp_path / "gmina.db"))
    env = {**os.environ, "GOLAB_LLM_SCRIPT": str(script_path)}

    async def scenario():
        client = RecordingClient()
        async with spawn_agent_process(client, sys.executable, *args, env=env, cwd=REPO) as (conn, _proc):
            await conn.initialize(protocol_version=PROTOCOL_VERSION)
            with pytest.raises(RequestError) as err:
                await conn.prompt(session_id="nie-ma-takiej", prompt=[TextContentBlock(text="ewidencja")])
        return err.value, client

    error, client = asyncio.run(scenario())

    assert error.code == -32602
    assert client.chunks == []


def test_unknown_session_fails_before_turn_starts(tmp_path):
    llm = ScriptedLLM([Reply("Nie powinienem odpowiedzieć.")])
    agent = GolabAgent("gmina", tmp_path / "gmina.db", llm=llm)
    client = InProcessClient()
    agent.on_connect(client)

    with pytest.raises(RequestError) as err:
        asyncio.run(agent.prompt("nie-ma-takiej", [TextContentBlock(type="text", text="ewidencja")]))

    assert err.value.code == -32602
    assert llm.requests == [] and client.updates == []
    assert not (tmp_path / "gmina.db").exists()


def test_mcp_servers_are_logged_and_ignored(tmp_path, caplog):
    agent = GolabAgent("gmina", tmp_path / "gmina.db", llm=ScriptedLLM([Reply("ok")]))
    server = McpServerStdio(name="fs", command="/bin/true", args=[], env=[])

    with caplog.at_level("WARNING", logger="golab.acp"):
        asyncio.run(agent.new_session(cwd=str(tmp_path), mcp_servers=[]))
        assert caplog.records == []
        session = asyncio.run(agent.new_session(cwd=str(tmp_path), mcp_servers=[server]))

    assert "MCP" in caplog.records[0].getMessage()
    assert session.session_id


def test_step_limit_returns_max_turn_requests_and_keeps_answer(tmp_path):
    llm = ScriptedLLM([Reply(content="", tool_calls=[ToolCall("fuel_ledger", {})])])

    async def scenario():
        agent = GolabAgent("gmina", tmp_path / "gmina.db", llm=llm)
        client = InProcessClient(agent)
        session_id, prompt = await _prompt(agent, client, tmp_path, "ewidencja")
        stop_reason = (await asyncio.wait_for(prompt, 5)).stop_reason
        await asyncio.get_running_loop().shutdown_default_executor()
        return stop_reason, client, agent._history[session_id]

    stop_reason, client, history = asyncio.run(scenario())

    assert stop_reason == "max_turn_requests"
    assert sum(c.title == tool_title("fuel_ledger", {}) for c in client.tool_calls) == MAX_STEPS
    (answer,) = client.chunks
    assert answer.strip()
    assert len(history) == 1


@pytest.mark.parametrize(
    "name, args, title",
    [
        ("propose_fuel_plan", {}, "Liczę plan paliwowy (2 h)"),
        ("propose_fuel_plan", {"hours": 3.5}, "Liczę plan paliwowy (3.5 h)"),
        ("record_delivery", {"generator_id": "AGR-P3", "liters": 90, "plan_id": None}, "Zapis tankowania AGR-P3: 90 l"),
        ("record_delivery", {"generator_id": "AGR-P3", "liters": "dużo"}, "Zapis tankowania"),
        ("approve_plan", {"plan_id": None}, "Zatwierdzenie planu (ostatni zaproponowany)"),
        ("read_photo", {"path": "data/dps/zeszyt_agregatu/kartka1.png"}, "Czytam zdjęcie data/dps/zeszyt_agregatu/kartka1.png"),
        ("nowe_narzedzie", {"x": 1}, "nowe_narzedzie(x=1)"),
    ],
)
def test_tool_titles_are_polish(name, args, title):
    assert tool_title(name, args) == title


def test_initialize_warms_up_model_once(tmp_path):
    class WarmLLM:
        model = "warm"

        def __init__(self):
            self.warmed = 0

        def warm_up(self):
            self.warmed += 1

    async def scenario():
        llm = WarmLLM()
        agent = GolabAgent("gmina", tmp_path / "gmina.db", llm=llm)
        await agent.initialize(PROTOCOL_VERSION)
        await agent.initialize(PROTOCOL_VERSION)
        await agent._warm_up
        return llm.warmed

    assert asyncio.run(scenario()) == 1
