import asyncio
import sys
from typing import Any

from acp import PROTOCOL_VERSION, Client, spawn_agent_process
from acp.schema import AgentMessageChunk, TextContentBlock


class RecordingClient(Client):
    def __init__(self) -> None:
        self.chunks: list[str] = []

    async def session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
        if isinstance(update, AgentMessageChunk) and isinstance(update.content, TextContentBlock):
            self.chunks.append(update.content.text)


async def _roundtrip(tmp_path) -> tuple[Any, str, str]:
    client = RecordingClient()
    args = ("-m", "golab.cli", "acp", "--node", "stacja-orlik", "--db", str(tmp_path / "s.db"))
    async with spawn_agent_process(client, sys.executable, *args) as (conn, _proc):
        init = await conn.initialize(protocol_version=PROTOCOL_VERSION)
        session = await conn.new_session(cwd=str(tmp_path), mcp_servers=[])
        result = await conn.prompt(session_id=session.session_id, prompt=[TextContentBlock(text="ile paliwa?")])
    return init, result.stop_reason, "".join(client.chunks).strip()


def test_echo_over_stdio(tmp_path):
    init, stop_reason, reply = asyncio.run(_roundtrip(tmp_path))
    assert init.agent_info.title == "GołąbAI – stacja-orlik"
    assert stop_reason == "end_turn"
    assert reply == "GołąbAI [stacja-orlik]: ile paliwa?"
