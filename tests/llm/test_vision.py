from __future__ import annotations

import pytest

from golab.events.store import EventStore
from golab.ingest.photo import ingest_photo
from golab.llm.client import Reply
from golab.llm.vision import DEFAULT_VISION_MODEL, NOTEBOOK_SCHEMA, PROMPT, read_image, vision_llm
from golab.schemas import Source

AGR_DPS = {
    "id": "AGR-DPS", "obiekt": "DPS Leśna", "node": "dps-lesna", "moc_kw": 8.0, "paliwo_litry": 18.0,
    "pojemnosc_zbiornika_l": 60.0, "spalanie_l_h": 3.0, "krytyczny": True, "mobilny": False,
}


class FakeLLM:
    model = "fake"

    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[dict] = []

    def chat(self, messages, tools=None, format=None) -> Reply:
        self.calls.append({"messages": messages, "format": format})
        return Reply(content=self.content)


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "k.png"
    path.write_bytes(b"png")
    return path


def test_read_image_sends_prompt_and_image_with_schema(photo):
    llm = FakeLLM('{"agregat_id": "AGR-DPS", "wiersze": []}')

    result = read_image(photo, llm=llm)

    (call,) = llm.calls
    (message,) = call["messages"]
    assert message["content"] == PROMPT
    assert message["images"] == [b"png"]
    assert call["format"] is NOTEBOOK_SCHEMA
    assert result == {"agregat_id": "AGR-DPS", "wiersze": []}


def test_invalid_json_gives_empty_dict(photo):
    assert read_image(photo, llm=FakeLLM("nie wiem")) == {}


def test_non_dict_json_gives_empty_dict(photo):
    assert read_image(photo, llm=FakeLLM("[1, 2]")) == {}


def test_vision_model_comes_from_env(monkeypatch):
    monkeypatch.setenv("GOLAB_VISION_MODEL", "qwen3.5:8b")
    assert vision_llm().model == "qwen3.5:8b"


def test_vision_model_defaults_to_qwen35_4b(monkeypatch):
    monkeypatch.delenv("GOLAB_VISION_MODEL", raising=False)
    assert DEFAULT_VISION_MODEL == "qwen3.5:4b"
    assert vision_llm().model == "qwen3.5:4b"


def test_read_image_result_ingests_as_unconfirmed_reading(tmp_path, photo):
    store = EventStore(tmp_path / "gmina.db", node="gmina")
    try:
        store.new_event("status", "agregat", AGR_DPS, Source(file="data/gmina/agregaty.xlsx", locator="Agregaty!A4:I4"), "test")
        llm = FakeLLM(
            '{"agregat_id": "AGR-DPS", "wiersze": [{"data": "2026-12-05", "godzina": "08:00", '
            '"paliwo_litry": 12.5, "wpisal": "K. Wrona", "pewnosc": 0.9}]}'
        )

        result = ingest_photo(store, photo, lambda p: read_image(p, llm=llm), root=None)

        (ev,) = store.all(subject="odczyt_zeszytu")
        assert ev.value["potwierdzone"] is False
        assert ev.value["paliwo_litry"] == 12.5
        assert result.event_ids == [ev.id]
    finally:
        store.close()
