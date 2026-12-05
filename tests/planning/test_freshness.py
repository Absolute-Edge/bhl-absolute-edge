"""Świeżość danych agregatów (#58 B7): liczy się czas pomiaru, a gdy go brak – jawnie czas wczytania."""

from datetime import UTC, datetime, timedelta

from fuel_scenario import GENERATORS, add_generator

from golab.planning.fuel import blocked_resources_report, forecast_generators
from golab.planning.plan import fuel_plan_report, propose_fuel_plan

NOW = datetime(2026, 12, 5, 14, 0, tzinfo=UTC)


def measured(hours_ago: float) -> str:
    return (NOW - timedelta(hours=hours_ago)).isoformat()


def store_with_times(empty_store, times):
    from fuel_scenario import add_station

    add_station(empty_store)
    for row, (gen, t) in enumerate(zip(GENERATORS, times), start=2):
        add_generator(empty_store, {**gen, "czas_pomiaru": t} if t else gen, row)
    return empty_store


def test_stale_measurement_is_flagged_even_if_file_was_loaded_just_now(empty_store):
    store = store_with_times(empty_store, [measured(8), measured(1), measured(1), measured(1)])

    report = forecast_generators(store, now=NOW)

    (warning,) = report.data["freshness_warnings"]
    assert "AGR-P3" in warning and "8.0 h" in warning
    assert warning in report.summary


def test_fresh_measurements_give_no_freshness_warning(empty_store):
    store = store_with_times(empty_store, [measured(1)] * 4)

    assert forecast_generators(store, now=NOW).data["freshness_warnings"] == []


def test_missing_measurement_time_is_said_explicitly(store):
    report = forecast_generators(store)

    (warning,) = report.data["freshness_warnings"]
    assert "czas wczytania, nie pomiaru" in warning
    assert all(g in warning for g in ("AGR-P3", "AGR-SZTAB", "AGR-DPS"))


def test_freshness_does_not_change_plan_or_forecast_numbers(empty_store):
    store = store_with_times(empty_store, [measured(8)] * 4)

    plan = propose_fuel_plan(store)

    assert [(s.generator_id, s.hours_left, s.liters) for s in plan.queue] == [
        ("AGR-P3", 3.75, 90.0), ("AGR-SZTAB", 5.0, 60.0), ("AGR-DPS", 6.0, 42.0)]
    assert plan.warnings == []


def test_plan_report_warns_about_stale_generators(empty_store):
    store = store_with_times(empty_store, [measured(8), measured(1), measured(1), measured(1)])

    report = fuel_plan_report(store, now=NOW)

    assert any("AGR-P3" in w for w in report.data["freshness_warnings"])


def test_station_measurement_time_drives_station_freshness(empty_store):
    from fuel_scenario import STATION_VALUE, add_station

    add_station(empty_store, {**STATION_VALUE, "czas_pomiaru": measured(9)})

    report = blocked_resources_report(empty_store, now=NOW)

    assert any("9.0 h" in w for w in report.data["warnings"])
