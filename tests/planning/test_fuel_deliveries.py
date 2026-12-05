"""Tankowania w prognozie i planie (#58 B2): wydane paliwo zmienia czas do wyczerpania i stan stacji."""

from fuel_scenario import GENERATORS, add_generator

from golab.events.ledger import record_delivery
from golab.planning.fuel import blocked_resources_report, cite, forecast_generators
from golab.planning.plan import approve_plan, propose_fuel_plan


def approved_plan(store):
    plan = propose_fuel_plan(store)
    approve_plan(store, plan.id, "wójt")
    return plan


def deliver(store, plan, generator_id, liters):
    return record_delivery(store, plan.id, generator_id, liters, "wójt", "kierowca OSP")


def row(report, generator_id):
    return next(g for g in report.data["generators"] if g["id"] == generator_id)


def test_delivery_after_generator_state_adds_fuel_with_citation(store):
    plan = approved_plan(store)
    delivery = deliver(store, plan, "AGR-P3", 90)

    report = forecast_generators(store)

    p3 = row(report, "AGR-P3")
    assert p3["paliwo_litry"] == 120.0
    assert p3["hours_left"] == 15.0
    assert delivery.id in p3["event_ids"]
    assert delivery.id in report.event_ids
    assert cite(delivery.id) in report.summary


def test_forecast_order_follows_fuel_after_delivery(store):
    plan = approved_plan(store)
    deliver(store, plan, "AGR-P3", 90)

    order = [g["id"] for g in forecast_generators(store).data["generators"]]

    assert order == ["AGR-SZTAB", "AGR-DPS", "AGR-P3"]


def test_new_generator_state_after_delivery_replaces_it(store):
    """Nowszy pomiar ze zbiornika zawiera już tankowanie: nie doliczamy go drugi raz."""
    plan = approved_plan(store)
    delivery = deliver(store, plan, "AGR-P3", 90)
    add_generator(store, {**GENERATORS[0], "paliwo_litry": 110.0}, 2)

    p3 = row(forecast_generators(store), "AGR-P3")

    assert p3["paliwo_litry"] == 110.0
    assert delivery.id not in p3["event_ids"]


def test_fuel_never_exceeds_tank_capacity(store):
    plan = approved_plan(store)
    deliver(store, plan, "AGR-P3", 200)

    report = forecast_generators(store)

    assert row(report, "AGR-P3")["paliwo_litry"] == 120.0
    assert any("AGR-P3" in w and "pojemność" in w for w in report.data["warnings"])


def test_station_stock_drops_by_delivered_liters(store):
    plan = approved_plan(store)
    delivery = deliver(store, plan, "AGR-P3", 90)

    report = blocked_resources_report(store)

    (blocked,) = report.data["blocked"]
    assert blocked["fuel"]["on"] == 7910.0
    assert blocked["fuel"]["pb"] == 5000.0
    assert delivery.id in blocked["event_ids"]
    assert "7910 l ON" in report.summary
    assert cite(delivery.id) in report.summary


def test_plan_after_all_deliveries_has_nothing_to_refuel(store):
    plan = approved_plan(store)
    for slot in plan.queue:
        deliver(store, plan, slot.generator_id, slot.liters)

    after = propose_fuel_plan(store)

    assert after.queue == []
    assert after.id != plan.id


def test_partial_delivery_leaves_the_rest_in_the_queue(store):
    plan = approved_plan(store)
    deliver(store, plan, "AGR-P3", 50)

    after = propose_fuel_plan(store)

    p3 = next(s for s in after.queue if s.generator_id == "AGR-P3")
    assert p3.liters == 40.0
