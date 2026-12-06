"""Placówka w Air: „Przygotuj pakiet dla gminy” to jeden krok, eksport woła kod, a model tylko streszcza (#222)."""

import asyncio
import shutil
from pathlib import Path
from typing import Any

import pytest
from acp.schema import AllowedOutcome, RequestPermissionResponse, TextContentBlock

from golab.acp.bundles import OUTBOX_ENV, wants_export
from golab.acp.server import GolabAgent
from golab.llm.client import Reply, ScriptedLLM, ToolCall

REPO = Path(__file__).resolve().parents[2]
NODE = "stacja-orlik"


@pytest.mark.parametrize("text", [
    "Przygotuj pakiet dla gminy",
    "Przygotuj pakiet dla gminy i zapisz go na pendrive.",
    "wyślij pakiet do gminy",
    "Możesz przygotować pakiet?",
    "zrób pakiet",
    "Eksportuj pakiet na pendrive",
])
def test_export_requests(text):
    assert wants_export(text)


@pytest.mark.parametrize("text", [
    "Co wyjdzie w pakiecie do gminy?",
    "Pokaż podgląd pakietu",
    "Czy wysłaliśmy już pakiet?",
    "Czy ceny wyjdą w pakiecie?",
    "Ile paliwa ma stacja?",
    "Przygotuj raport",
])
def test_other_questions_go_to_model(text):
    assert not wants_export(text)


class RecordingClient:
    def __init__(self, choose: str) -> None:
        self.choose = choose
        self.permissions: list[Any] = []

    async def request_permission(self, session_id: str, tool_call: Any, options: list[Any], **kwargs: Any) -> RequestPermissionResponse:
        self.permissions.append(tool_call)
        return RequestPermissionResponse(outcome=AllowedOutcome(outcome="selected", option_id=self.choose))

    async def session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
        pass


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.delenv(OUTBOX_ENV, raising=False)
    root = tmp_path / "stacja"
    for name in ("config/profiles", "data/stacja_orlik"):
        shutil.copytree(REPO / name, root / name)
    return root


def _turn(tmp_path: Path, root: Path, llm: ScriptedLLM, text: str, choose: str, node: str = NODE) -> RecordingClient:
    async def scenario() -> RecordingClient:
        agent, client = GolabAgent(node, tmp_path / f"{node}.db", llm=llm), RecordingClient(choose)
        agent.on_connect(client)
        session = await agent.new_session(cwd=str(root))
        await agent.prompt(session.session_id, [TextContentBlock(type="text", text=text)])
        await asyncio.get_running_loop().shutdown_default_executor()
        return client

    return asyncio.run(scenario())


def test_consent_writes_bundle_in_one_model_step(tmp_path, station):
    llm = ScriptedLLM([Reply("Pakiet zapisany.")])
    client = _turn(tmp_path, station, llm, "Przygotuj pakiet dla gminy", "allow")

    (tool_call,) = client.permissions
    assert tool_call.title == "Wysłać pakiet do gminy?"
    assert len(llm.requests) == 1
    assert [m.get("tool_name") for m in llm.requests[0] if m["role"] == "tool"] == ["export_bundle"]
    assert len(list((station / "var/outbox").glob(f"{NODE}__gmina__*.golab"))) == 1


def test_refusal_leaves_no_bundle(tmp_path, station):
    llm = ScriptedLLM([Reply("Nie wysłano.")])
    client = _turn(tmp_path, station, llm, "Przygotuj pakiet dla gminy", "reject")

    assert len(client.permissions) == 1
    assert len(llm.requests) == 1
    assert not (station / "var/outbox").exists()


def test_preview_question_is_left_to_model(tmp_path, station):
    llm = ScriptedLLM([Reply("", [ToolCall("preview_export", {})]), Reply("Wyjdą stany paliwa.")])
    client = _turn(tmp_path, station, llm, "Co wyjdzie w pakiecie do gminy?", "allow")

    assert client.permissions == []
    assert len(llm.requests) == 2
    assert not (station / "var/outbox").exists()

