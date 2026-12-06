"""Narzędzie zaproponuj_trase_patrolu (#184): karta trasy z ev:, zapis zdarzenia dopiero po zgodzie operatora."""

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from golab.acp.base import Approval, ToolContext, ToolError
from golab.acp.loop import ALLOW, REJECT, run_turn
from golab.acp.patrol import ROUTE_SUBJECT, propose_patrol_route
from golab.acp.tools import V2_TOOLS_ENV, NoInput, tools_for
from golab.audit.blackbox import BlackBox
from golab.events.store import EventStore
from golab.ingest.meldunki import AUTHOR
from golab.llm.client import Reply, ScriptedLLM, ToolCall
from golab.schemas import Source, make_event

REPO = Path(__file__).resolve().parents[2]
NOW = datetime.now().astimezone().replace(microsecond=0)
MEASURED = NOW - timedelta(hours=1)
ROADS = [("gmina", "W1", "D-1", 4), ("W1", "wodociag", "D-6", 8), ("gmina", "kpp", "D-18", 3), ("wodociag", "dps-lesna", "D-9", 6)]


def _add(store, node, type, subject, value, author="ingest_source"):
    ev = make_event(node, len(store.all(node=node)) + 1, type, subject, value, Source(file=f"{node}.xlsx", locator="A2"), author)
    store.append(ev)
    return ev


@pytest.fixture
def store(tmp_path):
    s = EventStore(tmp_path / "gmina.db", node="gmina")
    for od, do, odcinek, czas in ROADS:
        _add(s, "gmina", "status", "droga", {"od": od, "do": do, "odcinek": odcinek, "czas_min": czas, "stan": "przejezdna",
                                             "czas_pomiaru": MEASURED.isoformat()})
    _add(s, "gmina", "status", "placowka_rejestr", {"id": "dps-lesna", "nazwa": "dps-lesna", "typ": "inna", "x": 1, "y": 1,
                                                     "klasa": "A", "ludzie": 100, "ludzie_lezacy": 0, "oczekiwany_meldunek_h": 4,
                                                     "kanal_kontaktu": "patrol"})
    _add(s, "dps-lesna", "status", "stan_placowki", {"czas_pomiaru": (NOW - timedelta(hours=7)).isoformat()})
    yield s
    s.close()


@pytest.fixture
def ctx(store, tmp_path):
    return ToolContext(store=store, node="gmina", root=tmp_path, operator="wojt")


def _kurier(store):
    for pole, w in (("dostepny", True), ("wyjazd", NOW.isoformat()), ("powrot", (NOW + timedelta(hours=3)).isoformat())):
        _add(store, "gmina", "resource", "kurier", {"jednostka": "kpp", "typ": "kurier", "pole": pole, "wiarygodnosc": "srednia",
                                                    "kanal": "radio", "wartosc": w, "czas_pomiaru": MEASURED.isoformat()},
             author=AUTHOR)


def _routes(store):
    return store.all(type="plan", subject=ROUTE_SUBJECT)


def test_card_cites_sources_and_nothing_is_written_before_consent(ctx, store):
    _kurier(store)

    approval = propose_patrol_route(ctx, NoInput(), NOW)

    assert isinstance(approval, Approval)
    assert "patrol kpp: wyjazd" in approval.text
    assert "dps-lesna przez D-18, D-1, D-6, D-9" in approval.text
    assert "[ev:" in approval.text
    assert approval.details["przystanki"] == ["dps-lesna"]
    assert _routes(store) == []


def test_allow_writes_approved_route_event_with_cards(ctx, store):
    _kurier(store)
    approval = propose_patrol_route(ctx, NoInput(), NOW)

    result = approval.on_allow()

    [ev] = _routes(store)
    assert ev.value["status"] == "approved" and ev.value["operator"] == "wojt"
    assert ev.value["id"] == approval.details["route_id"]
    assert [s["node"] for s in ev.value["trasy"][0]["przystanki"]] == ["dps-lesna"]
    assert ev.value["trasy"][0]["przystanki"][0]["odcinki"][0] == {"odcinek": "D-18", "od": "kpp", "do": "gmina"}
    assert result.event_ids[0] == ev.id
    assert f"[ev:{ev.id[:8]}]" in result.summary
    assert set(ev.value["event_ids"]) <= set(result.event_ids)


def test_reject_writes_nothing(ctx, store):
    _kurier(store)

    result = propose_patrol_route(ctx, NoInput(), NOW).on_reject()

    assert "odrzucona" in result.summary
    assert _routes(store) == []


def test_same_route_keeps_its_id(ctx, store):
    _kurier(store)

    first = propose_patrol_route(ctx, NoInput(), NOW).details["route_id"]
    later = propose_patrol_route(ctx, NoInput(), NOW + timedelta(minutes=1)).details["route_id"]

    assert first == later


def test_without_patrol_there_is_nothing_to_approve(ctx, store):
    with pytest.raises(ToolError, match="brak dostępnego patrolu"):
        propose_patrol_route(ctx, NoInput(), NOW)


class _Emitter:
    def __init__(self, decision):
        self.decision = decision

    def tool_started(self, call_id, tool, name, args): ...

    def tool_finished(self, call_id, result, error): ...

    def request_permission(self, call_id, approval):
        return self.decision


@pytest.mark.parametrize("decision, written", [(ALLOW, 1), (REJECT, 0)])
def test_loop_asks_operator_before_sending_patrol(ctx, store, monkeypatch, decision, written):
    monkeypatch.setenv(V2_TOOLS_ENV, "1")
    _kurier(store)
    llm = ScriptedLLM([Reply("", [ToolCall("zaproponuj_trase_patrolu", {})]), Reply("Gotowe.")])
    box = BlackBox(":memory:", "gmina")
    try:
        turn = run_turn(llm, tools_for("gmina"), ctx, box, "s1", [], "Wyślij patrol po pakiety", _Emitter(decision))
    finally:
        box.close()

    assert len(_routes(store)) == written
    assert [(c.name, c.title, c.error) for c in turn.calls] == [("zaproponuj_trase_patrolu", "Liczę trasę patrolu po pakiety", None)]
