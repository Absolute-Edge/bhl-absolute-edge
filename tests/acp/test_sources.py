from pathlib import Path

import pytest

from golab.acp.loop import run_turn
from golab.acp.tools import AuditInput, SourceRefInput, ToolContext, ToolError, tools_for
from golab.audit.blackbox import BlackBox
from golab.llm.client import Reply, ScriptedLLM, ToolCall
from golab.llm.smoke import _seed
from golab.schemas import Source

REPO = Path(__file__).resolve().parents[2]


class _Quiet:
    def tool_started(self, call_id, tool, name, args): ...

    def tool_finished(self, call_id, result, error): ...

    def request_permission(self, call_id, approval): ...


@pytest.fixture
def gmina(tmp_path):
    store = _seed(tmp_path, REPO, "gmina")
    box = BlackBox(tmp_path / "gmina.db", "gmina")
    yield ToolContext(store=store, node="gmina", root=REPO, operator="wojt", box=box)
    box.close()
    store.close()


def _station_copy(ctx):
    return next(e for e in ctx.store.all() if e.node == "stacja-orlik" and "paliwo_on_litry" in e.value)


def _show(ctx, ref):
    return tools_for(ctx.node)["show_source"].run(ctx, SourceRefInput(ref=ref))


@pytest.mark.parametrize("form", ["{id}", "[ev:{id}]", "ev:{id}"])
def test_show_source_by_cited_id_leads_to_station_excel(gmina, form):
    copy = _station_copy(gmina)
    result = _show(gmina, form.format(id=copy.id[:8]))

    assert "data/stacja_orlik/stany.xlsx" in result.summary
    assert copy.source.locator in result.summary
    assert f"oryginał ev:{copy.value['_pochodzi_z'][:8]} jest w dzienniku węzła stacja-orlik" in result.summary
    assert result.event_ids == [copy.id]


def test_show_source_by_number_from_answer(gmina):
    copy = _station_copy(gmina)
    result = _show(gmina, str(copy.value["paliwo_on_litry"]))

    assert f"ev:{copy.id[:8]}" in result.summary
    assert copy.id in result.event_ids


def test_show_source_follows_confirmation_to_photo_reading(gmina):
    photo = Source(file="data/dps/zeszyt_agregatu/kartka1.jpg", locator="wiersz 3")
    reading = gmina.store.new_event("status", "odczyt_zeszytu", {"paliwo_litry": 57, "odczyt": "zdjecie"}, photo, "ocr")
    confirmed = gmina.store.new_event("status", "odczyt_zeszytu", {"potwierdzone": True, "potwierdza": reading.id}, photo, "wojt")

    result = _show(gmina, confirmed.id[:8])

    assert f"Potwierdza odczyt ev:{reading.id[:8]}: odczyt_zeszytu, plik data/dps/zeszyt_agregatu/kartka1.jpg, miejsce wiersz 3" in result.summary
    assert result.event_ids == [confirmed.id, reading.id]


@pytest.mark.parametrize("ref", ["deadbeef", "ile paliwa", "123456789"])
def test_show_source_unknown_ref_is_error_for_model(gmina, ref):
    with pytest.raises(ToolError):
        _show(gmina, ref)


def test_audit_log_shows_what_happened(gmina):
    gmina.box.prompt("s1", "Które agregaty skończą się najszybciej?")
    gmina.box.permission_decision("s1", "Zatwierdzić plan PLAN-1?", "allow", "wojt")

    result = tools_for("gmina")["audit_log"].run(gmina, AuditInput())

    assert "Które agregaty skończą się najszybciej?" in result.summary
    assert "decyzja wojt: allow" in result.summary


def test_audit_log_without_black_box_is_error_for_model(gmina):
    gmina.box = None
    with pytest.raises(ToolError):
        tools_for("gmina")["audit_log"].run(gmina, AuditInput())


def test_where_does_number_come_from_is_verified(gmina):
    copy = _station_copy(gmina)
    liters = copy.value["paliwo_on_litry"]
    reply = f"**Wniosek:** {liters} l ON pochodzi z Excela stacji Orlik [ev:{copy.id[:8]}]."
    llm = ScriptedLLM([Reply("", [ToolCall("show_source", {"ref": str(liters)})]), Reply(reply)])

    turn = run_turn(llm, tools_for("gmina"), gmina, gmina.box, "s1", [], f"Skąd {liters} l?", _Quiet())

    assert turn.verified
    assert "data/stacja_orlik/stany.xlsx" in turn.text
    assert [e["name"] for e in gmina.box.recent() if e["kind"] == "tool_call"] == ["show_source"]


def test_show_source_on_station_hides_fields_that_stay_home(tmp_path):
    store = _seed(tmp_path, REPO, "stacja-orlik")
    ctx = ToolContext(store=store, node="stacja-orlik", root=REPO, operator="wlasciciel")
    event = next(e for e in store.all() if "paliwo_on_litry" in e.value)
    try:
        result = _show(ctx, event.id[:8])
    finally:
        store.close()

    assert f"paliwo_on_litry={event.value['paliwo_on_litry']}" in result.summary
    assert "cena_on" not in result.summary and "obroty_dzien" not in result.summary
    assert "nie wychodzą z placówki" in result.summary
