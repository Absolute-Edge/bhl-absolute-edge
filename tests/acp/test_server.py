import asyncio
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from acp import PROTOCOL_VERSION, Client, spawn_agent_process
from acp.schema import (
    AgentMessageChunk,
    AllowedOutcome,
    RequestPermissionResponse,
    TextContentBlock,
    ToolCallProgress,
    ToolCallStart,
)

from golab.sync.bundle import MAGIC
from golab.sync.crypto import generate_keys, trust

REPO = Path(__file__).resolve().parents[2]


class RecordingClient(Client):
    def __init__(self, choose: str = "allow") -> None:
        self.chunks: list[str] = []
        self.tool_calls: list[ToolCallStart] = []
        self.tool_updates: list[ToolCallProgress] = []
        self.permissions: list[tuple[Any, list[Any]]] = []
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
    assert [c.title.split("(")[0] for c in client.tool_calls] == ["ingest_source", "forecast_generators"]
    assert [u.status for u in client.tool_updates] == ["completed", "completed"]
    assert {c.tool_call_id for c in client.tool_calls} == {u.tool_call_id for u in client.tool_updates}
    forecast = client.tool_updates[1].raw_output
    assert [g["id"] for g in forecast["data"]["generators"]] == ["AGR-P3", "AGR-SZTAB", "AGR-DPS"]
    assert [g["hours_left"] for g in forecast["data"]["generators"]] == [3.75, 5.0, 6.0]

    reply = "".join(client.chunks)
    assert "3.75 h" in reply
    assert "Źródła:" in reply
    assert "data/gmina/agregaty.xlsx" in reply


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
    assert "cena_on" in tool_call.content[0].content.text.split("Zostają na stacji")[1]
    assert [o.kind for o in options] == ["allow_once", "reject_once"]
    assert [u.status for u in client.tool_updates] == ["completed", "completed"]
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
