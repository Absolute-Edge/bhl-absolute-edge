from datetime import UTC, datetime, timedelta

import pytest
from fuel_scenario import GENERATORS, STATION_VALUE, add_generator, add_station

from golab.planning.fuel import (
    blocked_resources_report,
    find_blocked_resources,
    forecast_generators,
    hours_to_empty,
    load_generators,
)
from golab.schemas import Generator, Source, make_event


def test_scenario_has_one_blocked_station(store):
    (blocked,) = find_blocked_resources(store)

    station_ev = store.all(subject="stan_stacji")[0]
    assert blocked.node == "stacja-orlik"
    assert blocked.fuel == {"on": 8000.0, "pb": 5000.0}
    assert blocked.przylacze_agregatu is True
    assert blocked.moc_przylacza_kw == 20.0
    assert blocked.event_ids == [station_ev.id]
    assert blocked.reason == "8000 l ON i 5000 l PB, dystrybutor bez zasilania, przyłącze 20 kW"


def test_station_from_bundle_keeps_station_node_and_ignores_provenance_key(empty_store):
    value = {**STATION_VALUE, "_pochodzi_z": "abc"}
    ev = make_event("stacja-orlik", 1, "status", "stan_stacji", value, Source(file="data/stacja_orlik/stany.xlsx", locator="Stany!A2:C9"), "kierownik")
    empty_store.append(ev)

    (blocked,) = find_blocked_resources(empty_store)

    assert blocked.node == "stacja-orlik"
    assert blocked.fuel == {"on": 8000.0, "pb": 5000.0}


def test_station_with_working_dispenser_is_not_blocked(empty_store):
    add_station(empty_store, {**STATION_VALUE, "dystrybutor_dziala": True})
    assert find_blocked_resources(empty_store) == []


def test_station_without_fuel_is_not_blocked(empty_store):
    add_station(empty_store, {**STATION_VALUE, "paliwo_on_litry": 0.0, "paliwo_pb_litry": 0.0})
    assert find_blocked_resources(empty_store) == []


def test_unknown_dispenser_state_is_not_claimed_as_blocked(empty_store):
    value = {k: v for k, v in STATION_VALUE.items() if k != "dystrybutor_dziala"}
    add_station(empty_store, value)
    assert find_blocked_resources(empty_store) == []


def test_only_latest_station_state_counts(empty_store):
    add_station(empty_store)
    add_station(empty_store, {**STATION_VALUE, "dystrybutor_dziala": True}, locator="Stany!A2:C9#2")
    assert find_blocked_resources(empty_store) == []


def test_station_without_connector_reason(empty_store):
    add_station(empty_store, {**STATION_VALUE, "przylacze_agregatu": False, "paliwo_pb_litry": 0.0})
    (blocked,) = find_blocked_resources(empty_store)
    assert blocked.przylacze_agregatu is False
    assert blocked.fuel == {"on": 8000.0, "pb": 0.0}
    assert blocked.reason == "8000 l ON, dystrybutor bez zasilania, brak przyłącza agregatu"


def test_stale_station_state_gives_freshness_warning(empty_store):
    old = datetime(2026, 12, 5, 6, 0, tzinfo=UTC)
    empty_store.append(make_event("stacja-orlik", 1, "status", "stan_stacji", STATION_VALUE, Source(file="x.xlsx", locator="Stany!A2:C9"), "k", ts=old))

    report = blocked_resources_report(empty_store, now=old + timedelta(hours=7))

    assert len(report.event_ids) == 1
    assert "stacja-orlik" in report.data["warnings"][0] and "7.0 h" in report.data["warnings"][0]

    fresh = blocked_resources_report(empty_store, now=old + timedelta(hours=5))
    assert fresh.data["warnings"] == []


def test_load_generators_takes_latest_event_per_id(store):
    add_generator(store, {**GENERATORS[0], "paliwo_litry": 10.0}, row=99)

    gens = {g.id: g for g in load_generators(store)}

    assert set(gens) == {"AGR-P3", "AGR-SZTAB", "AGR-DPS", "AGR-ZK"}
    assert gens["AGR-P3"].paliwo_litry == 10.0
    assert store.get(gens["AGR-P3"].event_id).source.locator == "Agregaty!A99:I99"


@pytest.mark.parametrize(("fuel", "burn", "expected"), [(30, 8, 3.75), (20, 4, 5.0), (18, 3, 6.0), (10, 3, 3.33)])
def test_hours_to_empty(fuel, burn, expected):
    g = Generator(**{**GENERATORS[0], "paliwo_litry": fuel, "spalanie_l_h": burn}, event_id="x")
    assert hours_to_empty(g) == expected


def test_forecast_lists_critical_generators_soonest_first(store):
    result = forecast_generators(store)

    rows = result.data["generators"]
    assert [(r["id"], r["hours_left"]) for r in rows] == [("AGR-P3", 3.75), ("AGR-SZTAB", 5.0), ("AGR-DPS", 6.0)]
    gens = {g.id: g for g in load_generators(store)}
    assert result.event_ids == [gens["AGR-P3"].event_id, gens["AGR-SZTAB"].event_id, gens["AGR-DPS"].event_id]
    assert "AGR-P3" in result.summary and "3.75 h" in result.summary
    assert f"[ev:{gens['AGR-P3'].event_id[:8]}]" in result.summary


def test_forecast_gives_range_for_burn_rate_uncertainty(store):
    result = forecast_generators(store)

    rows = result.data["generators"]
    # 30 l przy 8 l/h ±20%: 30/9.6 = 3.125 → 3.1 w dół, 30/6.4 = 4.6875 → 4.7 w górę; środek i kolejka bez zmian
    assert [(r["id"], r["hours_min"], r["hours_left"], r["hours_max"]) for r in rows] == [
        ("AGR-P3", 3.1, 3.75, 4.7),
        ("AGR-SZTAB", 4.1, 5.0, 6.3),
        ("AGR-DPS", 5.0, 6.0, 7.5),
    ]
    assert "zakres 3.1–4.7 h" in result.summary and "±20%" in result.summary

    from golab.audit.citations import validate_answer

    gens = {g.id: g for g in load_generators(store)}
    answer = f"AGR-P3 wystarczy na 3,75 h, zakres 3,1–4,7 h przy spalaniu ±20% [ev:{gens['AGR-P3'].event_id[:8]}]."
    assert validate_answer(answer, [result], store).ok


def test_generator_without_burn_rate_goes_to_warnings_not_forecast(empty_store):
    add_generator(empty_store, {**GENERATORS[0], "spalanie_l_h": 0.0}, row=2)
    add_generator(empty_store, {k: v for k, v in GENERATORS[1].items() if k != "spalanie_l_h"}, row=3)
    add_generator(empty_store, GENERATORS[2], row=4)

    result = forecast_generators(empty_store)

    assert [r["id"] for r in result.data["generators"]] == ["AGR-DPS"]
    warnings = " ".join(result.data["warnings"])
    assert "AGR-P3" in warnings and "AGR-SZTAB" in warnings and "brak danych o spalaniu" in warnings
    assert "brak danych o spalaniu" in result.summary
