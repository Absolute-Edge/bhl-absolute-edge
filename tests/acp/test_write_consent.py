"""#77: zapis tankowania i import pakietu tylko po zgodzie operatora; #76c: tylko plany własnego węzła."""

from pathlib import Path

import pytest

from golab.acp.tools import BundleInput, DeliveryInput, PlanIdInput, ToolContext, ToolError, tools_for
from golab.events.store import EventStore
from golab.llm.smoke import _seed
from golab.planning.plan import SUBJECT as PLAN_SUBJECT
from golab.profiles import load_profile
from golab.schemas import EventType, Source
from golab.sync.bundle import preview_export, write_bundle

REPO = Path(__file__).resolve().parents[2]
TOOLS = tools_for("gmina")


@pytest.fixture
def gmina(tmp_path):
    store = _seed(tmp_path, REPO, "gmina")
    yield ToolContext(store=store, node="gmina", root=REPO, operator="wojt")
    store.close()


@pytest.fixture
def approved(gmina):
    TOOLS["propose_fuel_plan"].run(gmina, TOOLS["propose_fuel_plan"].input())
    TOOLS["approve_plan"].run(gmina, PlanIdInput()).on_allow()
    return gmina


def _deliver(ctx, liters, generator="AGR-P3", kierowca="Kowalski"):
    return TOOLS["record_delivery"].run(ctx, DeliveryInput(generator_id=generator, liters=liters, kierowca=kierowca))


def _deliveries(ctx):
    return ctx.store.all(type=EventType.delivery)


def test_write_tools_are_edits():
    assert TOOLS["record_delivery"].kind == TOOLS["import_bundle"].kind == "edit"


def test_delivery_is_written_only_after_consent(approved):
    approval = _deliver(approved, 90)

    assert _deliveries(approved) == []
    assert approval.title == "Zapisać tankowanie AGR-P3: 90 l?"
    assert "Kierowca: Kowalski. Zleca: wojt." in approval.text
    assert "zatankowano już 0 l" in approval.text
    assert "UWAGA" not in approval.text
    result = approval.on_allow()
    (event,) = _deliveries(approved)
    assert result.event_ids == [event.id]
    assert event.value["liters"] == 90 and event.author == "wojt"


def test_refused_delivery_writes_nothing(approved):
    result = _deliver(approved, 90).on_reject()

    assert "Brak zgody" in result.summary
    assert result.event_ids == []
    assert _deliveries(approved) == []


def test_dialog_says_when_delivery_exceeds_plan(approved):
    planned = _deliver(approved, 1).details["planned"]
    _deliver(approved, 90).on_allow()

    approval = _deliver(approved, planned)

    assert approval.details["done"] == 90
    assert approval.details["over_plan"] == 90
    assert "UWAGA: to 90 l ponad plan dla AGR-P3." in approval.text


def test_generator_outside_plan_fails_without_dialog(approved):
    with pytest.raises(ToolError, match="Agregatu AGR-NIEMA nie ma w kolejce planu"):
        _deliver(approved, 10, generator="AGR-NIEMA")


def test_delivery_needs_approved_plan(gmina):
    TOOLS["propose_fuel_plan"].run(gmina, TOOLS["propose_fuel_plan"].input())

    with pytest.raises(ToolError, match="Nie ma planu zatwierdzonego"):
        _deliver(gmina, 10)


def test_foreign_approved_plan_is_ignored(gmina, tmp_path):
    other = EventStore(tmp_path / "obcy.db", "stacja-orlik")
    queue = [{"order": 1, "generator_id": "AGR-P3", "obiekt": "x", "hours_left": 1.0, "liters": 500.0, "event_ids": []}]
    foreign = other.new_event(
        EventType.plan, PLAN_SUBJECT, {"id": "PLAN-OBCY", "status": "approved", "power": None, "queue": queue},
        Source(file="obcy.py", locator="x"), "obcy",
    )
    other.close()
    gmina.store.append(foreign)

    with pytest.raises(ToolError, match="Nie ma planu zatwierdzonego"):
        _deliver(gmina, 10)
    with pytest.raises(ToolError, match="Nie ma planu do zatwierdzenia"):
        TOOLS["approve_plan"].run(gmina, PlanIdInput())


@pytest.fixture
def inbox(tmp_path):
    station = _seed(tmp_path / "s", REPO, "stacja-orlik")
    root = tmp_path / "gmina"
    write_bundle(preview_export(station, load_profile(REPO / "config/profiles/stacja_paliw.yaml"), "gmina"), root / "var/inbox")
    station.close()
    store = EventStore(tmp_path / "gmina.db", "gmina")
    yield ToolContext(store=store, node="gmina", root=root, operator="wojt")
    store.close()


def test_import_is_written_only_after_consent(inbox):
    approval = TOOLS["import_bundle"].run(inbox, BundleInput())

    assert inbox.store.all() == []
    assert approval.title == "Zaimportować pakiet od stacja-orlik?"
    assert "NIEPODPISANY" in approval.text
    assert approval.details["new"] == approval.details["events"] > 0
    assert "- status/stan_stacji:" in approval.text
    result = approval.on_allow()
    assert result.data["added"] == approval.details["events"]
    assert inbox.store.all(node="stacja-orlik")


def test_refused_import_writes_nothing(inbox):
    result = TOOLS["import_bundle"].run(inbox, BundleInput()).on_reject()

    assert "Brak zgody na import" in result.summary
    assert inbox.store.all() == []
    assert list((inbox.root / "var/inbox").glob("*.golab"))
