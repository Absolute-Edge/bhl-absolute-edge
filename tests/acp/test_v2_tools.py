"""Narzędzia gminy v2 (#104) za flagą GOLAB_V2_TOOLS: rejestr, zatwierdzanie planu operacyjnego i pętla agenta."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from golab.acp.base import Approval, ToolContext
from golab.acp.loop import ALLOW, run_turn
from golab.acp.tools import V2_TOOLS_ENV, AnyPlanIdInput, ImpactInput, NoInput, PlanIdInput, PlanInput, tools_for
from golab.audit.blackbox import BlackBox
from golab.events.store import EventStore
from golab.llm.client import Reply, ScriptedLLM, ToolCall
from golab.llm.smoke import _seed
from golab.logistics.plan import describe_operational_plan, load_operational_plan, propose_operational_plan
from golab.schemas import Source, make_event

REPO = Path(__file__).resolve().parents[2]
NOW = datetime.now().astimezone().replace(microsecond=0)
MEASURED = NOW - timedelta(hours=1)
ROADS = [
    ("gmina", "budowlana-polna", "D-3", 5),
    ("gmina", "W1", "D-1", 4),
    ("W1", "wodociag", "D-6", 8),
    ("W1", "apteka-lipowa", "D-4", 3),
    ("gmina", "osp-lesna", "D-17", 2),
    ("gmina", "stacja-orlik", "D-2", 6),
    ("gmina", "kpp", "D-18", 3),
    ("wodociag", "dps-lesna", "D-9", 6),
    ("W1", "gosp-brzozowa", "D-10", 15),
]


class Recorder:
    def __init__(self, decision: str = ALLOW) -> None:
        self.started: list[str] = []
        self.finished: list[tuple[str, str | None]] = []
        self.asked = []
        self.decision = decision

    def tool_started(self, call_id, tool, name, args):
        self.started.append(name)

    def tool_finished(self, call_id, result, error):
        self.finished.append((call_id, error))

    def request_permission(self, call_id, approval):
        self.asked.append(approval)
        return self.decision


def _turn(llm, ctx, decision=ALLOW):
    rec = Recorder(decision)
    box = BlackBox(":memory:", ctx.node)
    try:
        result = run_turn(llm, tools_for(ctx.node), ctx, box, "s1", [], "?", rec, None)
    finally:
        box.close()
    return result, rec


def _call(name, **args):
    return Reply("", [ToolCall(name, args)])


def add(store, node, type, subject, value, author="ingest_source"):
    ev = make_event(node, len(store.all(node=node)) + 1, type, subject, value, Source(file=f"{node}.xlsx", locator="A2"), author)
    store.append(ev)
    return ev


def road(store, od, do, odcinek, czas):
    return add(store, "gmina", "status", "droga", {"od": od, "do": do, "odcinek": odcinek, "czas_min": czas, "stan": "przejezdna",
                                                   "czas_pomiaru": MEASURED.isoformat()})


def need(store, node, hours, **value):
    return add(store, node, "need", "potrzeba", {"kategoria": "agregat", "ilosc": 1, "jm": "szt",
                                                 "termin": (NOW + timedelta(hours=hours)).isoformat(), **value})


def offer(store, node, **value):
    return add(store, node, "offer", "oferta", {"zasob": "agregat", "ilosc_oferowana": 1, "jm": "szt", **value})


def generator(store, gid, node, moc_kw, krytyczny=False):
    return add(store, "gmina", "status", "agregat", {"id": gid, "obiekt": node, "node": node, "moc_kw": moc_kw, "paliwo_litry": 60.0,
                                                     "pojemnosc_zbiornika_l": 100.0, "spalanie_l_h": 7.0, "krytyczny": krytyczny,
                                                     "mobilny": True, "czas_pomiaru": MEASURED.isoformat()})


@pytest.fixture
def store(tmp_path):
    s = EventStore(tmp_path / "gmina.db", node="gmina")
    for row in ROADS:
        road(s, *row)
    need(s, "wodociag", 4, moc_kw_min=25)
    offer(s, "budowlana-polna", moc_kw=30, dostepne_do=(NOW + timedelta(hours=8)).isoformat())
    generator(s, "AGR-OSP", "osp-lesna", 12)
    yield s
    s.close()


@pytest.fixture
def ctx(store):
    return ToolContext(store=store, node="gmina", root=REPO, operator="wojt")


@pytest.fixture
def v2(monkeypatch):
    monkeypatch.setenv(V2_TOOLS_ENV, "1")


def test_flag_off_keeps_mvp_tools(monkeypatch):
    monkeypatch.delenv(V2_TOOLS_ENV, raising=False)
    names = tools_for("gmina")
    assert not {"situation_overview", "impact_analysis", "propose_operational_plan"} & set(names)
    assert tools_for("gmina")["approve_plan"].schema() == {
        "type": "function",
        "function": {
            "name": "approve_plan",
            "description": "Zatwierdza plan paliwowy. Wymaga zgody operatora gminy.",
            "parameters": {
                "additionalProperties": False,
                "properties": {
                    "plan_id": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                        "default": None,
                        "description": "Id planu z wyniku propose_fuel_plan; puste = ostatni zaproponowany plan",
                        "title": "Plan Id",
                    }
                },
                "type": "object",
            },
        },
    }

    monkeypatch.setenv(V2_TOOLS_ENV, "0")
    assert list(tools_for("gmina")) == list(names)


def test_flag_on_adds_v2_tools_and_swaps_approve(monkeypatch):
    monkeypatch.delenv(V2_TOOLS_ENV, raising=False)
    off = tools_for("gmina")
    facility_off = list(tools_for("stacja-orlik"))
    monkeypatch.setenv(V2_TOOLS_ENV, "1")
    on = tools_for("gmina")

    assert list(on) == list(off) + ["situation_overview", "impact_analysis", "propose_operational_plan",
                                         "zaproponuj_trase_patrolu"]
    assert on["approve_plan"].input is AnyPlanIdInput
    assert all(on[name] is tool for name, tool in off.items() if name != "approve_plan")
    assert list(tools_for("stacja-orlik")) == facility_off


def test_approve_operational_plan_shows_describe_and_allow_writes_approved(ctx, store, v2):
    pid = propose_operational_plan(store, NOW).data["plan"]["id"]
    approval = tools_for("gmina")["approve_plan"].run(ctx, AnyPlanIdInput(plan_id=pid))

    assert isinstance(approval, Approval)
    assert approval.text == describe_operational_plan(load_operational_plan(store, pid))
    approval.on_allow()
    plan = load_operational_plan(store, pid)
    assert plan["status"] == "approved"
    assert plan["operator"] == "wojt"


def test_reject_operational_plan_writes_rejected(ctx, store, v2):
    pid = propose_operational_plan(store, NOW).data["plan"]["id"]
    approval = tools_for("gmina")["approve_plan"].run(ctx, AnyPlanIdInput(plan_id=pid))

    approval.on_reject()
    assert load_operational_plan(store, pid)["status"] == "rejected"


def test_empty_plan_id_picks_latest_proposed_operational_plan(ctx, store, v2):
    pid = propose_operational_plan(store, NOW).data["plan"]["id"]
    approval = tools_for("gmina")["approve_plan"].run(ctx, AnyPlanIdInput())

    assert approval.details["plan_id"] == pid


@pytest.mark.parametrize("flag", ["0", "1"])
def test_mvp_approve_plan_still_works(tmp_path, monkeypatch, flag):
    monkeypatch.setenv(V2_TOOLS_ENV, flag)
    (tmp_path / flag).mkdir()
    store = _seed(tmp_path / flag, REPO, "gmina")
    ctx = ToolContext(store=store, node="gmina", root=REPO, operator="wojt")
    try:
        pid = tools_for("gmina")["propose_fuel_plan"].run(ctx, PlanInput()).data["plan"]["id"]
        # Flaga włączona: approve_plan przyjmuje też id planu paliwowego i nadal idzie ścieżką MVP.
        approval = tools_for("gmina")["approve_plan"].run(ctx, AnyPlanIdInput() if flag == "1" else PlanIdInput())
        assert approval.text.startswith(f"Plan {pid} (proposed)")
        approval.on_allow()
        assert store.all(subject="plan_paliwowy")[-1].value["status"] == "approved"
    finally:
        store.close()


def test_loop_proposes_then_approves_operational_plan(store, v2):
    ctx = ToolContext(store=store, node="gmina", root=REPO, operator="wojt")
    llm = ScriptedLLM([_call("propose_operational_plan"), _call("approve_plan"), Reply("Plan zatwierdzony.")])
    _, rec = _turn(llm, ctx)

    assert [n for n in rec.started if n != "ingest_source"] == ["propose_operational_plan", "approve_plan"]
    assert all(error is None for _, error in rec.finished)
    assert len(rec.asked) == 1
    assert rec.asked[0].title.startswith("Zatwierdzić plan operacyjny")
    assert load_operational_plan(store)["status"] == "approved"


def test_v2_results_are_compact(ctx, store, v2):
    tools = tools_for("gmina")
    # Większy plan niż w fixturze: przy jednym przydziale pełny opis jest krótszy od zwartego wyniku.
    for i, node in enumerate(["dps-lesna", "kpp", "apteka-lipowa", "gosp-brzozowa", "stacja-orlik", "osp-lesna"]):
        need(store, node, 3 + i, moc_kw_min=10)
        generator(store, f"AGR-{i}", node, 8)
    propose_operational_plan(store, NOW)
    full_text = describe_operational_plan(load_operational_plan(store))
    cases = [("situation_overview", NoInput()), ("impact_analysis", ImpactInput(co_jesli=["wodociag"])), ("propose_operational_plan", NoInput())]
    for name, args in cases:
        result = tools[name].run(ctx, args)
        assert len(json.dumps(result.data, ensure_ascii=False)) < 300, name
        # Pusta kolejka w fixturze: _situation oddaje pełny wynik bez cytatów, więc sprawdzamy cytaty tylko w wersji zwartej.
        if name != "situation_overview" or "pozycji" in result.data:
            for event_id in result.event_ids:
                assert f"ev:{event_id[:8]}" in result.summary, name
        if name == "propose_operational_plan":
            assert "Pełny plan" in result.summary
            assert len(result.summary) < len(full_text)


def test_approval_result_is_small(ctx, store, v2):
    pid = propose_operational_plan(store, NOW).data["plan"]["id"]
    approval = tools_for("gmina")["approve_plan"].run(ctx, AnyPlanIdInput(plan_id=pid))
    result = approval.on_allow()

    assert set(result.data) == {"plan_id", "status", "event_id"}
    assert result.data["status"] == "approved"
