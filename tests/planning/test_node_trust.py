"""#76 K1: planowanie bierze od innych węzłów tylko to, co wolno im zgłosić, i nie wierzy czasom z przyszłości.

Rejestr agregatów, plany i ewidencja tankowań to dane gminy. Od stacji bierzemy stan stacji,
a odczyt zeszytu tylko od węzła, któremu agregat przypisano w rejestrze (albo od samej gminy).
"""

from datetime import UTC, datetime, timedelta

from fuel_scenario import GENERATORS, STATION_NODE, STATION_VALUE, add_station
from test_plan_cycle import DEMO_PLAN_ID

from golab.planning.fuel import blocked_resources_report, critical_forecast, find_blocked_resources, forecast_generators
from golab.planning.plan import load_plan, propose_fuel_plan
from golab.schemas import Source, make_event

NEXT_YEAR = datetime.now(UTC) + timedelta(days=365)
SRC = Source(file="pakiet.golab", locator="zdarzenie")


def foreign(store, node, type_, subject, value, ts=None):
    """Zdarzenie, które przyszło w pakiecie z innego węzła (import sprawdza tylko podpis i węzeł)."""
    ev = make_event(node, len(store.all(node=node)) + 1, type_, subject, value, SRC, "intruz", ts=ts)
    store.append(ev)
    return ev


def own_future(store, type_, subject, value):
    """Zdarzenie gminy z zegarem przestawionym o rok do przodu."""
    ev = make_event(store.node, len(store.all(node=store.node)) + 1, type_, subject, value, SRC, "test", ts=NEXT_YEAR)
    store.append(ev)
    return ev


def queue(store):
    return [(s.generator_id, s.hours_left, s.liters) for s in propose_fuel_plan(store).queue]


def hours(store):
    return {g.id: h for g, h in critical_forecast(store)[0]}


def reading(gen_id, litry, when=None):
    t = when or datetime.now() + timedelta(minutes=5)
    return {"agregat_id": gen_id, "data": t.strftime("%Y-%m-%d"), "godzina": t.strftime("%H:%M"),
            "paliwo_litry": litry, "potwierdzone": True}


DEMO_QUEUE = [("AGR-P3", 3.75, 90.0), ("AGR-SZTAB", 5.0, 60.0), ("AGR-DPS", 6.0, 42.0)]


def test_foreign_approved_plan_does_not_approve_ours(store):
    plan = propose_fuel_plan(store)
    forged = {**plan.model_dump(mode="json"), "status": "approved", "operator": "wójt"}
    foreign(store, STATION_NODE, "plan", "plan_paliwowy", forged, ts=NEXT_YEAR)

    again = propose_fuel_plan(store)

    assert (again.id, again.status) == (DEMO_PLAN_ID, "proposed")
    assert load_plan(store, DEMO_PLAN_ID)[1].node == "gmina"


def test_foreign_node_cannot_overwrite_our_generator_registry(store):
    sztab = {**GENERATORS[1], "krytyczny": False, "paliwo_litry": 80.0}
    ev = foreign(store, STATION_NODE, "status", "agregat", sztab, ts=NEXT_YEAR)

    assert queue(store) == DEMO_QUEUE
    warnings = critical_forecast(store)[1]
    assert any(STATION_NODE in w and ev.id[:8] in w for w in warnings)


def test_foreign_node_cannot_add_a_generator(store):
    fake = {**GENERATORS[3], "id": "AGR-FAKE", "moc_kw": 100.0, "krytyczny": True}
    foreign(store, STATION_NODE, "status", "agregat", fake)

    assert "AGR-FAKE" not in hours(store)
    assert propose_fuel_plan(store).power.generator_id == "AGR-ZK"


def test_own_generator_event_from_the_future_does_not_win(store):
    ev = own_future(store, "status", "agregat", {**GENERATORS[0], "paliwo_litry": 120.0})

    assert hours(store)["AGR-P3"] == 3.75
    assert any("przyszłości" in w and ev.id[:8] in w for w in critical_forecast(store)[1])


def test_reading_from_node_that_does_not_own_the_generator_is_ignored(store):
    ev = foreign(store, STATION_NODE, "status", "odczyt_zeszytu", reading("AGR-DPS", 60.0))

    assert hours(store)["AGR-DPS"] == 6.0
    assert any(STATION_NODE in w and ev.id[:8] in w for w in critical_forecast(store)[1])


def test_reading_from_the_generator_owner_is_used(store):
    foreign(store, "dps-lesna", "status", "odczyt_zeszytu", reading("AGR-DPS", 9.0))

    assert hours(store)["AGR-DPS"] == 3.0


def test_reading_dated_in_the_future_is_ignored(store):
    ev = foreign(store, "dps-lesna", "status", "odczyt_zeszytu", reading("AGR-DPS", 60.0, when=NEXT_YEAR.astimezone()))

    assert hours(store)["AGR-DPS"] == 6.0
    assert any("przyszłości" in w and ev.id[:8] in w for w in critical_forecast(store)[1])


def test_foreign_delivery_changes_neither_forecast_nor_station(store):
    value = {"generator_id": "AGR-P3", "liters": 90.0, "stacja": STATION_NODE, "operator": "wójt"}
    foreign(store, STATION_NODE, "delivery", "tankowanie", value)

    assert hours(store)["AGR-P3"] == 3.75
    (blocked,) = find_blocked_resources(store)
    assert blocked.fuel["on"] == 8000.0


def test_station_state_from_the_future_does_not_win(store):
    ev = foreign(store, STATION_NODE, "status", "stan_stacji", {**STATION_VALUE, "dystrybutor_dziala": True}, ts=NEXT_YEAR)

    (blocked,) = find_blocked_resources(store)
    assert blocked.event_ids[0] != ev.id
    assert any("przyszłości" in w and ev.id[:8] in w for w in blocked_resources_report(store).data["warnings"])


def test_measurement_time_in_the_future_counts_as_unmeasured(empty_store):
    from fuel_scenario import add_generator

    add_station(empty_store)
    for row, gen in enumerate(GENERATORS, start=2):
        add_generator(empty_store, {**gen, "czas_pomiaru": NEXT_YEAR.isoformat()}, row)

    (warning,) = forecast_generators(empty_store).data["freshness_warnings"]
    assert "czas wczytania, nie pomiaru" in warning


def test_demo_numbers_unchanged(store):
    assert queue(store) == DEMO_QUEUE
    assert propose_fuel_plan(store).id == DEMO_PLAN_ID
    assert critical_forecast(store)[1] == []
