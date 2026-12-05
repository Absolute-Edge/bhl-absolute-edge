from datetime import UTC, datetime, timedelta

import pytest

from golab.events.ledger import fuel_ledger, record_delivery
from golab.events.store import EventStore
from golab.schemas import EventType, Source, make_event

PLAN_ID = "PLAN-abc123def456"
QUEUE = [("AGR-P3", "Pompownia P3", 3.75, 90.0), ("AGR-SZTAB", "Sztab gminy", 5.0, 60.0), ("AGR-DPS", "DPS Leśna", 6.0, 42.0)]  # razem 192 l


def plan_value(status="proposed", **extra):
    return {"id": PLAN_ID, "status": status,
            "power": {"generator_id": "AGR-ZK", "to_node": "stacja-orlik", "hours": 2.0, "fuel_needed_l": 14.0},
            "queue": [{"order": i + 1, "generator_id": g, "obiekt": o, "hours_left": h, "liters": l, "event_ids": []} for i, (g, o, h, l) in enumerate(QUEUE)],
            "warnings": [], "source_event_ids": [], **extra}


def propose(store):
    return store.new_event(EventType.plan, "plan_paliwowy", plan_value(), Source(file="src/golab/planning/plan.py", locator=f"propose_fuel_plan:{PLAN_ID}"), "propose_fuel_plan")


def decide(store, status, proposed_event):
    return store.new_event(EventType.plan, "plan_paliwowy", plan_value(status, operator="wojt", decyzja_dla=proposed_event.id), Source(file="src/golab/planning/plan.py", locator=f"{status}_plan:{PLAN_ID}"), "wojt")


def approved_plan(store):
    return decide(store, "approved", propose(store))


def test_three_deliveries_by_plan_give_192_liters(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved = approved_plan(store)
    deliveries = [
        record_delivery(store, PLAN_ID, "AGR-P3", 90.0, "wojt"),
        record_delivery(store, PLAN_ID, "AGR-SZTAB", 60.0, "wojt"),
        record_delivery(store, PLAN_ID, "AGR-DPS", 42.0, "wojt", kierowca="Kowalski"),
    ]
    result = fuel_ledger(store)
    assert result.data["razem_wydane_l"] == 192
    assert result.data["razem_zaplanowane_l"] == 192
    assert all(a["roznica_l"] == 0 for a in result.data["agregaty"])
    assert result.data["ostrzezenia"] == []
    assert "192" in result.summary
    assert len(result.data["tankowania"]) == 3
    assert all(row["zlecil"] == "wojt" for row in result.data["tankowania"])
    assert set(result.event_ids) == {d.id for d in deliveries} | {approved.id}

    first = deliveries[0]
    assert first.type == EventType.delivery
    assert first.subject == "tankowanie"
    assert first.value["stacja"] == "stacja-orlik"
    assert first.source.locator == f"record_delivery:{approved.id}"


def test_delivery_to_proposed_plan_is_rejected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    propose(store)
    with pytest.raises(ValueError, match="zatwierdzonego planu"):
        record_delivery(store, PLAN_ID, "AGR-P3", 90.0, "wojt")
    assert store.all(type=EventType.delivery) == []


def test_delivery_to_rejected_plan_is_rejected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    decide(store, "rejected", propose(store))
    with pytest.raises(ValueError, match="zatwierdzonego planu"):
        record_delivery(store, PLAN_ID, "AGR-P3", 90.0, "wojt")


def test_unknown_plan_is_rejected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    with pytest.raises(ValueError, match="Nieznany plan"):
        record_delivery(store, PLAN_ID, "AGR-P3", 90.0, "wojt")


def test_generator_outside_plan_queue_is_rejected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    with pytest.raises(ValueError, match="nie ma w kolejce"):
        record_delivery(store, PLAN_ID, "AGR-ZK", 10.0, "wojt")


@pytest.mark.parametrize("liters", [0, -5, float("nan")])
def test_non_positive_liters_are_rejected(tmp_path, liters):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    with pytest.raises(ValueError, match="większą od zera"):
        record_delivery(store, PLAN_ID, "AGR-P3", liters, "wojt")


def test_empty_operator_is_rejected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    with pytest.raises(ValueError):
        record_delivery(store, PLAN_ID, "AGR-P3", 10.0, "")


def test_two_identical_deliveries_are_two_events(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    first = record_delivery(store, PLAN_ID, "AGR-P3", 45.0, "wojt")
    second = record_delivery(store, PLAN_ID, "AGR-P3", 45.0, "wojt")
    assert first.id != second.id
    assert len(store.all(type=EventType.delivery)) == 2
    agregaty = {a["agregat"]: a for a in fuel_ledger(store).data["agregaty"]}
    assert agregaty["AGR-P3"]["wydane_l"] == 90
    assert fuel_ledger(store).data["ostrzezenia"] == []


def test_identical_deliveries_in_same_clock_tick_stay_separate(tmp_path, monkeypatch):
    import golab.events.ledger as ledger

    frozen = datetime(2026, 12, 5, 12, tzinfo=UTC)
    monkeypatch.setattr(ledger, "datetime", type("FrozenDT", (), {"now": staticmethod(lambda tz=None: frozen)}))
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    record_delivery(store, PLAN_ID, "AGR-P3", 45.0, "wojt")
    record_delivery(store, PLAN_ID, "AGR-P3", 45.0, "wojt")
    assert len(store.all(type=EventType.delivery)) == 2


def test_over_plan_delivery_is_recorded_with_warning(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    delivery = record_delivery(store, PLAN_ID, "AGR-P3", 100.0, "wojt")
    assert store.get(delivery.id) is not None
    result = fuel_ledger(store)
    assert "Przekroczenia planu" in result.summary
    assert "AGR-P3" in result.summary
    agregaty = {a["agregat"]: a for a in result.data["agregaty"]}
    assert agregaty["AGR-P3"]["roznica_l"] == 10
    assert len(result.data["ostrzezenia"]) == 1


def test_empty_ledger(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    result = fuel_ledger(store)
    assert result.summary == "Brak tankowań w ewidencji."
    assert result.event_ids == []


def test_delivery_ignores_foreign_plan(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    # Obcy węzeł wstawiony wprost do magazynu: nie może zatwierdzić planu.
    store.append(make_event("stacja-orlik", 1, EventType.plan, "plan_paliwowy", plan_value("approved"), Source(file="x", locator="y"), "obcy"))
    with pytest.raises(ValueError, match="Nieznany plan"):
        record_delivery(store, PLAN_ID, "AGR-P3", 90.0, "wojt")
    assert store.all(type=EventType.delivery) == []


def test_own_approved_plan_wins_over_later_foreign_rejection(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approved_plan(store)
    future = datetime.now(UTC) + timedelta(days=365)
    store.append(make_event("stacja-orlik", 1, EventType.plan, "plan_paliwowy", plan_value("rejected"), Source(file="x", locator="y"), "obcy", ts=future))
    delivery = record_delivery(store, PLAN_ID, "AGR-P3", 90.0, "wojt")
    assert delivery.type == EventType.delivery
