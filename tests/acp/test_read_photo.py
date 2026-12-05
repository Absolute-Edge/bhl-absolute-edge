"""#49: zdjęcie zeszytu → odczyt do potwierdzenia przez operatora; bez zgody nic nie wchodzi do prognozy."""

from datetime import datetime, timedelta

import pytest

import golab.acp.tools as tools
from golab.acp.base import Approval, ToolContext, ToolError
from golab.acp.tools import PhotoInput, tools_for
from golab.events.store import EventStore
from golab.planning.fuel import READING_SUBJECT, cite, forecast_generators
from golab.schemas import Source, ToolResult

REJECTED = tools.REJECTED_READING
TOOLS = tools_for("gmina")
AGR_DPS = {
    "id": "AGR-DPS", "obiekt": "DPS Leśna", "node": "gmina", "moc_kw": 8.0, "paliwo_litry": 18.0,
    "pojemnosc_zbiornika_l": 60.0, "spalanie_l_h": 3.0, "krytyczny": True, "mobilny": False,
}


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    now = datetime.now().astimezone()
    reading_at = now - timedelta(hours=1)
    odczyt = {
        "agregat_id": "AGR-DPS",
        "wiersze": [
            {"data": reading_at.strftime("%Y-%m-%d"), "godzina": reading_at.strftime("%H:%M"), "paliwo_litry": 30.0,
             "wpisal": "A. Zięba", "pewnosc": 0.95},
            {"data": reading_at.strftime("%Y-%m-%d"), "godzina": (reading_at - timedelta(minutes=1)).strftime("%H:%M"),
             "paliwo_litry": None, "wpisal": None, "pewnosc": None},
        ],
    }
    monkeypatch.setattr(tools, "read_image", lambda path: odczyt)
    store = EventStore(tmp_path / "gmina.db", node="gmina")
    store.new_event(
        "status", "agregat", {**AGR_DPS, "czas_pomiaru": (now - timedelta(hours=3)).isoformat()},
        Source(file="data/gmina/agregaty.xlsx", locator="Agregaty!A4:I4"), "test",
    )
    (tmp_path / "kartka1.png").write_bytes(b"png")
    yield ToolContext(store=store, node="gmina", root=tmp_path, operator="wojt")
    store.close()


def _read(ctx, path="kartka1.png"):
    return TOOLS["read_photo"].run(ctx, PhotoInput(path=path))


def _confirmed(ctx):
    return [e for e in ctx.store.all(subject=READING_SUBJECT) if e.value.get("potwierdzone") is True]


def _dps_liters(result):
    (gen,) = [g for g in result.data["generators"] if g["id"] == "AGR-DPS"]
    return gen["paliwo_litry"], gen["event_ids"]


def test_read_photo_is_gmina_edit_tool_only():
    assert TOOLS["read_photo"].kind == "edit"
    assert "read_photo" not in tools_for("stacja-orlik")


def test_reading_waits_for_operator_and_flags_gaps(ctx):
    approval = _read(ctx)

    assert isinstance(approval, Approval)
    assert all(e.value["potwierdzone"] is False for e in ctx.store.all(subject=READING_SUBJECT))
    assert "kartka1.png wiersz 1" in approval.text
    assert "30 l" in approval.text
    assert "SPRAWDŹ: nieczytelny" in approval.text
    assert approval.details["to_check"] == ["wiersz 2"]


def test_confirmed_reading_reaches_forecast(ctx):
    before, _ = _dps_liters(forecast_generators(ctx.store))
    assert before == 18.0

    result = _read(ctx).on_allow()

    assert len(result.event_ids) == 1
    forecast = forecast_generators(ctx.store)
    liters, sources = _dps_liters(forecast)
    assert liters == 30.0
    assert set(result.event_ids) <= set(sources)
    assert cite(result.event_ids[0]) in forecast.summary


def test_rejected_reading_writes_one_correction_and_nothing_else(ctx):
    result = _read(ctx).on_reject()

    (rejection,) = ctx.store.all(subject=REJECTED)
    assert rejection.type == "correction" and rejection.author == "wojt"
    assert result.event_ids == [rejection.id]
    assert _confirmed(ctx) == []
    liters, _ = _dps_liters(forecast_generators(ctx.store))
    assert liters == 18.0
    assert "odrzucony" in result.summary and "[ev:" in result.summary


def test_non_photo_is_rejected(ctx):
    (ctx.root / "x.txt").write_text("nie zdjęcie")

    with pytest.raises(ToolError, match="nie jest zdjęciem"):
        _read(ctx, "x.txt")


def test_path_outside_project_is_rejected(ctx):
    with pytest.raises(ToolError, match="wychodzi poza katalog"):
        _read(ctx, "../kartka1.png")


def test_photo_without_known_generator_returns_plain_result(ctx, monkeypatch):
    monkeypatch.setattr(tools, "read_image", lambda path: {"agregat_id": "AGR-NIEMA", "wiersze": []})

    result = _read(ctx)

    assert isinstance(result, ToolResult)
    assert result.event_ids == []


def test_same_photo_twice_confirms_once(ctx):
    _read(ctx).on_allow()

    result = _read(ctx).on_allow()

    assert "już potwierdzony" in result.summary
    assert len(_confirmed(ctx)) == 1
