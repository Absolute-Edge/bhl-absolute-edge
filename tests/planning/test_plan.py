import pytest
from fuel_scenario import GENERATORS, STATION_VALUE, add_generator, add_station

from golab.planning.fuel import load_generators
from golab.planning.plan import approve_plan, describe_plan, fuel_plan_report, load_plan, propose_fuel_plan, reject_plan
from golab.schemas import EventType, Plan


def _queue(plan: Plan):
    return [(s.order, s.generator_id, s.hours_left, s.liters) for s in plan.queue]


def test_scenario_plan_matches_golden_truth(store):
    plan = propose_fuel_plan(store)

    assert plan.status == "proposed"
    assert plan.power.model_dump() == {"generator_id": "AGR-ZK", "to_node": "stacja-orlik", "hours": 2.0, "fuel_needed_l": 14.0}
    assert _queue(plan) == [(1, "AGR-P3", 3.75, 90.0), (2, "AGR-SZTAB", 5.0, 60.0), (3, "AGR-DPS", 6.0, 42.0)]
    assert sum(s.liters for s in plan.queue) == 192.0
    assert plan.warnings == []


def test_plan_cites_every_event_it_used(store):
    plan = propose_fuel_plan(store)

    gens = {g.id: g.event_id for g in load_generators(store)}
    station = store.all(subject="stan_stacji")[0].id
    assert set(plan.source_event_ids) == {station, *gens.values()}
    assert plan.queue[0].event_ids == [gens["AGR-P3"]]


def test_plan_is_saved_as_proposed_plan_event(store):
    plan = propose_fuel_plan(store)

    (ev,) = store.all(type=EventType.plan, subject="plan_paliwowy")
    assert Plan.model_validate(ev.value) == plan


def test_plan_is_reproducible(store):
    a = propose_fuel_plan(store)
    b = propose_fuel_plan(store)

    assert a == b
    assert len(store.all(subject="plan_paliwowy")) == 1


def test_no_generator_strong_enough_gives_plan_without_power(empty_store):
    add_station(empty_store, {**STATION_VALUE, "moc_przylacza_kw": 40.0})
    for row, gen in enumerate(GENERATORS, start=2):
        add_generator(empty_store, gen, row)

    plan = propose_fuel_plan(empty_store)

    assert plan.power is None
    assert any("40 kW" in w for w in plan.warnings)
    assert [s.generator_id for s in plan.queue] == ["AGR-P3", "AGR-SZTAB", "AGR-DPS"]
    assert any("dopiero po zasileniu" in w for w in plan.warnings)


def test_station_without_connector_gives_plan_without_power(empty_store):
    add_station(empty_store, {**STATION_VALUE, "przylacze_agregatu": False})
    for row, gen in enumerate(GENERATORS, start=2):
        add_generator(empty_store, gen, row)

    plan = propose_fuel_plan(empty_store)

    assert plan.power is None
    assert "stacja bez przyłącza – potrzebny elektryk/agregat z rozdzielnią" in plan.warnings


def test_smallest_sufficient_mobile_generator_is_chosen(store):
    add_generator(store, {**GENERATORS[3], "id": "AGR-DUZY", "moc_kw": 60.0}, row=6)
    assert propose_fuel_plan(store).power.generator_id == "AGR-ZK"

    add_generator(store, {**GENERATORS[3], "id": "AGR-MALY", "moc_kw": 22.0, "spalanie_l_h": 5.0}, row=7)
    power = propose_fuel_plan(store).power
    assert (power.generator_id, power.fuel_needed_l) == ("AGR-MALY", 10.0)


def test_generator_without_fuel_for_the_hours_is_not_chosen(empty_store):
    add_station(empty_store)
    for row, gen in enumerate(GENERATORS, start=2):
        add_generator(empty_store, {**gen, "paliwo_litry": 10.0} if gen["id"] == "AGR-ZK" else gen, row)

    plan = propose_fuel_plan(empty_store)

    assert plan.power is None
    assert any("AGR-ZK" in w and "14 l" in w for w in plan.warnings)


def test_queue_is_cut_from_the_end_when_station_has_too_little_fuel(empty_store):
    add_station(empty_store, {**STATION_VALUE, "paliwo_on_litry": 100.0})
    for row, gen in enumerate(GENERATORS, start=2):
        add_generator(empty_store, gen, row)

    plan = propose_fuel_plan(empty_store)

    assert _queue(plan) == [(1, "AGR-P3", 3.75, 90.0), (2, "AGR-SZTAB", 5.0, 10.0)]
    assert any("AGR-DPS" in w and "100 l" in w for w in plan.warnings)


def test_no_blocked_station_gives_empty_plan_with_warning(empty_store):
    add_station(empty_store, {**STATION_VALUE, "dystrybutor_dziala": True})
    for row, gen in enumerate(GENERATORS, start=2):
        add_generator(empty_store, gen, row)

    plan = propose_fuel_plan(empty_store)

    assert plan.power is None and plan.queue == []
    assert any("brak zablokowanego paliwa" in w.lower() for w in plan.warnings)


def test_approve_plan_writes_approved_event(store):
    plan = propose_fuel_plan(store)

    ev = approve_plan(store, plan.id, operator="Anna Nowak (sztab)")

    assert ev.type == EventType.plan and ev.subject == "plan_paliwowy"
    assert ev.value["status"] == "approved" and ev.value["operator"] == "Anna Nowak (sztab)"
    approved, latest = load_plan(store, plan.id)
    assert approved.status == "approved" and latest.id == ev.id
    assert approved.queue == plan.queue


def test_reject_plan_writes_rejected_event(store):
    plan = propose_fuel_plan(store)

    ev = reject_plan(store, plan.id, operator="Anna Nowak (sztab)", reason="agregat ZK w naprawie")

    assert ev.value["status"] == "rejected" and ev.value["powod"] == "agregat ZK w naprawie"
    assert load_plan(store, plan.id)[0].status == "rejected"


def test_cannot_decide_unknown_or_already_decided_plan(store):
    with pytest.raises(ValueError, match="nieznany plan"):
        approve_plan(store, "PLAN-nieistnieje", operator="x")

    plan = propose_fuel_plan(store)
    approve_plan(store, plan.id, operator="x")
    with pytest.raises(ValueError, match="approved"):
        reject_plan(store, plan.id, operator="y")


def test_describe_plan_is_readable_for_operator(store):
    text = describe_plan(propose_fuel_plan(store))

    assert "AGR-ZK → stacja-orlik" in text and "2 h" in text and "14 l" in text
    assert "1. AGR-P3" in text and "90 l" in text and "192 l" in text


def test_fuel_plan_report_returns_tool_result(store):
    result = fuel_plan_report(store)

    assert result.data["plan"]["id"].startswith("PLAN-")
    assert set(result.event_ids) >= set(result.data["plan"]["source_event_ids"])
    assert "AGR-ZK" in result.summary and "192 l" in result.summary
