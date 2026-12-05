import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from acp import PROTOCOL_VERSION, Client, spawn_agent_process
from acp.schema import AgentMessageChunk, TextContentBlock, ToolCallProgress, ToolCallStart

REPO = Path(__file__).resolve().parents[2]


class RecordingClient(Client):
    def __init__(self) -> None:
        self.chunks: list[str] = []
        self.tool_calls: list[ToolCallStart] = []
        self.tool_updates: list[ToolCallProgress] = []

    async def session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
        if isinstance(update, AgentMessageChunk) and isinstance(update.content, TextContentBlock):
            self.chunks.append(update.content.text)
        elif isinstance(update, ToolCallStart):
            self.tool_calls.append(update)
        elif isinstance(update, ToolCallProgress):
            self.tool_updates.append(update)


async def _roundtrip(tmp_path, node: str, script: list[dict], text: str) -> tuple[Any, str, RecordingClient]:
    script_path = tmp_path / "llm.json"
    script_path.write_text(json.dumps(script), encoding="utf-8")
    client = RecordingClient()
    args = ("-m", "golab.cli", "acp", "--node", node, "--db", str(tmp_path / "var" / f"{node}.db"))
    env = {**os.environ, "GOLAB_LLM_SCRIPT": str(script_path)}
    async with spawn_agent_process(client, sys.executable, *args, env=env, cwd=REPO) as (conn, _proc):
        init = await conn.initialize(protocol_version=PROTOCOL_VERSION)
        session = await conn.new_session(cwd=str(REPO), mcp_servers=[])
        result = await conn.prompt(session_id=session.session_id, prompt=[TextContentBlock(text=text)])
    return init, result.stop_reason, client


def test_forecast_question_calls_tools_over_stdio(tmp_path):
    script = [
        {"tool_calls": [{"name": "ingest_source", "arguments": {}}]},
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


def test_permission_tool_is_not_executed_over_stdio(tmp_path):
    script = [
        {"tool_calls": [{"name": "export_bundle", "arguments": {}}]},
        {"content": "Eksport wymaga Twojej zgody."},
    ]
    _, stop_reason, client = asyncio.run(_roundtrip(tmp_path, "stacja-orlik", script, "wyślij pakiet do gminy"))

    assert stop_reason == "end_turn"
    assert [u.status for u in client.tool_updates] == ["failed"]
    assert "zgody operatora" in client.tool_updates[0].raw_output["error"]
