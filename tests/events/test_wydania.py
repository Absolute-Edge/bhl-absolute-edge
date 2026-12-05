import pytest

from golab.events.store import EventStore
from golab.events.wydania import in_field, issue_ledger, record_dispatch, record_handover
from golab.schemas import EventType, Source, make_event

PLAN_ID = "PLAN-op123456789a"
PRZYDZIALY = [
    {"zasob": "ON", "do": "szpital-pow", "ilosc": 300.0, "jm": "l"},
    {"zasob": "agregat 30 kW", "do": "SUW-1", "ilosc": 1, "jm": "szt"},
]


def plan_value(status="proposed", **extra):
    return {"id": PLAN_ID, "status": status, "przydzialy": PRZYDZIALY, **extra}


def approved_plan(store):
    proposed = store.new_event(EventType.plan, "plan_operacyjny", plan_value(), Source(file="src/golab/planning/plan.py", locator=f"propose:{PLAN_ID}"), "propose_plan")
    return store.new_event(EventType.plan, "plan_operacyjny", plan_value("approved", operator="wojt", decyzja_dla=proposed.id), Source(file="src/golab/planning/plan.py", locator=f"approved:{PLAN_ID}"), "wojt")


def test_dispatch_then_handover_clears_field(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved = approved_plan(store)
    dispatch = record_dispatch(store, PLAN_ID, "ON", "szpital-pow", 300.0, "wojt", pojazd="OSP-1")

    field = in_field(store)
    assert len(field) == 1
    assert field[0]["ilosc"] == 300
    assert field[0]["jm"] == "l"
    assert field[0]["pojazd"] == "OSP-1"

    handover = record_handover(store, PLAN_ID, "ON", "szpital-pow", 300.0, "wojt")
    assert in_field(store) == []

    row = {p["zasob"]: p for p in issue_ledger(store).data["pozycje"]}["ON"]
    assert row["wyjechalo"] == 300
    assert row["dostarczono"] == 300
    assert row["zaplanowane"] == 300

    assert dispatch.type == EventType.dispatch
    assert handover.type == EventType.delivery
    assert dispatch.subject == "wydanie"
    assert dispatch.value["plan_event_id"] == approved.id
    assert dispatch.value["operator"] == "wojt"
    assert dispatch.source.locator == f"record_dispatch:{approved.id}"


def test_partial_handover_leaves_rest_in_field(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    record_dispatch(store, PLAN_ID, "ON", "szpital-pow", 300.0, "wojt")
    record_handover(store, PLAN_ID, "ON", "szpital-pow", 200.0, "wojt")
    field = in_field(store)
    assert [f["ilosc"] for f in field] == [100]


@pytest.mark.parametrize("ilosc", [0, -5, True, float("nan")])
def test_invalid_quantity_is_rejected(tmp_path, ilosc):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    with pytest.raises(ValueError):
        record_dispatch(store, PLAN_ID, "ON", "szpital-pow", ilosc, "wojt")
    assert store.all(subject="wydanie") == []


def test_blank_operator_is_rejected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    with pytest.raises(ValueError):
        record_dispatch(store, PLAN_ID, "ON", "szpital-pow", 10.0, "  ")
    assert store.all(subject="wydanie") == []


def test_proposed_plan_is_rejected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    store.new_event(EventType.plan, "plan_operacyjny", plan_value(), Source(file="x", locator="y"), "propose_plan")
    with pytest.raises(ValueError, match="zatwierdzonego planu"):
        record_dispatch(store, PLAN_ID, "ON", "szpital-pow", 300.0, "wojt")
    assert store.all(subject="wydanie") == []


def test_unknown_plan_is_rejected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    with pytest.raises(ValueError, match="zatwierdzonego planu"):
        record_dispatch(store, PLAN_ID, "ON", "szpital-pow", 300.0, "wojt")
    assert store.all(subject="wydanie") == []


def test_item_outside_plan_is_rejected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    with pytest.raises(ValueError, match="nie ma w planie"):
        record_dispatch(store, PLAN_ID, "ON", "inny-szpital", 300.0, "wojt")
    assert store.all(subject="wydanie") == []


def test_foreign_approved_plan_is_rejected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    # Obcy węzeł wstawiony wprost do magazynu: nie może zatwierdzić wydania.
    store.append(make_event("stacja-orlik", 1, EventType.plan, "plan_operacyjny", plan_value("approved"), Source(file="x", locator="y"), "obcy"))
    with pytest.raises(ValueError, match="zatwierdzonego planu"):
        record_dispatch(store, PLAN_ID, "ON", "szpital-pow", 300.0, "wojt")
    assert store.all(subject="wydanie") == []


def test_over_delivery_gives_warning(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    record_dispatch(store, PLAN_ID, "ON", "szpital-pow", 300.0, "wojt")
    record_handover(store, PLAN_ID, "ON", "szpital-pow", 350.0, "wojt")
    result = issue_ledger(store)
    assert len(result.data["ostrzezenia"]) == 1
    assert "ON → szpital-pow" in result.data["ostrzezenia"][0]
    assert "Przekroczenia planu" in result.summary


PLAN_ID_2 = "PLAN-op2000000000b"
PRZYDZIALY_2 = [
    {"zasob": "ON", "od": "budowlana-polna", "do": "dps-lesna", "ilosc": 40.0, "jm": "l"},
    {"zasob": "ON", "od": "stacja-orlik", "do": "dps-lesna", "ilosc": 60.0, "jm": "l"},
]


def two_source_plan(store):
    value = {"id": PLAN_ID_2, "przydzialy": PRZYDZIALY_2}
    store.new_event(EventType.plan, "plan_operacyjny", {**value, "status": "proposed"}, Source(file="x", locator="y"), "propose_plan")
    return store.new_event(EventType.plan, "plan_operacyjny", {**value, "status": "approved", "operator": "wojt"}, Source(file="x", locator="z"), "wojt")


def test_same_item_from_two_sources_needs_od(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    two_source_plan(store)
    with pytest.raises(ValueError, match="podaj od"):
        record_dispatch(store, PLAN_ID_2, "ON", "dps-lesna", 10.0, "wojt")
    assert store.all(subject="wydanie") == []


def test_dispatch_and_handover_with_od_store_source(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    two_source_plan(store)
    dispatch = record_dispatch(store, PLAN_ID_2, "ON", "dps-lesna", 10.0, "wojt", od="stacja-orlik")
    assert dispatch.value["od"] == "stacja-orlik"
    handover = record_handover(store, PLAN_ID_2, "ON", "dps-lesna", 10.0, "wojt", od="stacja-orlik")
    assert handover.value["od"] == "stacja-orlik"


def test_od_outside_plan_is_rejected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    two_source_plan(store)
    with pytest.raises(ValueError, match="nie ma w planie"):
        record_dispatch(store, PLAN_ID_2, "ON", "dps-lesna", 10.0, "wojt", od="gdzies-indziej")
    assert store.all(subject="wydanie") == []


def test_mvp_plan_without_od_still_works(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    dispatch = record_dispatch(store, PLAN_ID, "ON", "szpital-pow", 300.0, "wojt")
    assert dispatch.value["od"] is None


def test_ledger_row_carries_od(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    two_source_plan(store)
    dispatch = record_dispatch(store, PLAN_ID_2, "ON", "dps-lesna", 10.0, "wojt", od="budowlana-polna")
    assert issue_ledger(store).data["wydania"][0]["od"] == dispatch.value["od"] == "budowlana-polna"
