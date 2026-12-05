from datetime import datetime, timedelta

from fuel_scenario import GENERATORS, add_generator

from golab.ingest.photo import confirm_reading, ingest_photo
from golab.planning.fuel import forecast_generators, load_generators
from golab.planning.plan import propose_fuel_plan


def photo(store, rows, tmp_path):
    return ingest_photo(store, tmp_path / "kartka.jpg", lambda _: {"agregat_id": "AGR-DPS", "wiersze": rows})


def dps_agregat_id(store):
    return next(g.event_id for g in load_generators(store) if g.id == "AGR-DPS")


def later(minutes: int) -> dict:
    """Data i godzina wpisu w zeszycie po wczytaniu arkusza (czas lokalny, jak w zeszycie)."""
    t = datetime.now() + timedelta(minutes=minutes)
    return {"data": t.strftime("%Y-%m-%d"), "godzina": t.strftime("%H:%M")}


def dps_reading(store, tmp_path, litry=9.0, minutes=5):
    """Odczyt zeszytu DPS, już potwierdzony przez wójta."""
    row = {**later(minutes), "paliwo_litry": litry}
    original = photo(store, [row], tmp_path).event_ids[0]
    return confirm_reading(store, original, "wójt")


def test_unconfirmed_reading_changes_nothing(store, tmp_path):
    before = forecast_generators(store).model_dump()

    photo(store, [{"data": "2026-12-05", "godzina": "08:00", "paliwo_litry": 9.0}], tmp_path)

    assert forecast_generators(store).model_dump() == before


def test_confirmed_newer_reading_overrides_fuel_level(store, tmp_path):
    confirmation = dps_reading(store, tmp_path)
    agregat_id = dps_agregat_id(store)

    result = forecast_generators(store)

    assert [(r["id"], r["hours_left"]) for r in result.data["generators"]] == [
        ("AGR-DPS", 3.0),
        ("AGR-P3", 3.75),
        ("AGR-SZTAB", 5.0),
    ]
    dps = result.data["generators"][0]
    assert dps["paliwo_litry"] == 9.0
    assert dps["event_ids"] == [agregat_id, confirmation.id]
    assert agregat_id in result.event_ids and confirmation.id in result.event_ids
    assert f"[ev:{agregat_id[:8]}]" in result.summary and f"[ev:{confirmation.id[:8]}]" in result.summary


def test_reading_older_than_agregat_event_is_ignored(store, tmp_path):
    dps_reading(store, tmp_path, minutes=-1)
    add_generator(store, {**GENERATORS[2], "paliwo_litry": 15.0}, row=99)
    new_agregat = dps_agregat_id(store)

    result = forecast_generators(store)

    dps = next(r for r in result.data["generators"] if r["id"] == "AGR-DPS")
    assert dps["hours_left"] == 5.0
    assert dps["event_ids"] == [new_agregat]


def test_latest_reading_by_data_and_godzina_wins_regardless_of_order(store, tmp_path):
    later_rows = [
        # Oba wpisy po wczytaniu arkusza, ale w granicach FUTURE_TOLERANCE (10 min): dalsza przyszłość jest odrzucana (#76).
        {**later(9), "paliwo_litry": 6.0},
        {**later(5), "paliwo_litry": 12.0},
    ]
    ingested = photo(store, later_rows, tmp_path).event_ids
    confirm_reading(store, ingested[0], "wójt")
    confirm_reading(store, ingested[1], "wójt")  # wcześniejszy wpis potwierdzony ostatni, mimo że to starszy odczyt

    result = forecast_generators(store)

    dps = next(r for r in result.data["generators"] if r["id"] == "AGR-DPS")
    assert dps["paliwo_litry"] == 6.0
    assert dps["hours_left"] == 2.0


def test_plan_queue_uses_confirmed_reading(store, tmp_path):
    confirmation = dps_reading(store, tmp_path)
    agregat_id = dps_agregat_id(store)

    plan = propose_fuel_plan(store)

    (slot,) = [s for s in plan.queue if s.generator_id == "AGR-DPS"]
    assert slot.event_ids == [agregat_id, confirmation.id]
    assert slot.liters == 60 - 9


def test_old_logbook_page_confirmed_now_does_not_override_newer_sheet(store, tmp_path):
    # Kartka z listopada potwierdzona dziś: arkusz jest nowszy, więc zostaje 18 l / 3 l/h = 6 h.
    old = photo(store, [{"data": "2026-11-16", "godzina": "10:30", "paliwo_litry": 57.0}], tmp_path).event_ids[0]
    confirmation = confirm_reading(store, old, "wójt")

    result = forecast_generators(store)

    dps = next(r for r in result.data["generators"] if r["id"] == "AGR-DPS")
    assert dps["hours_left"] == 6.0 and dps["event_ids"] == [dps_agregat_id(store)]
    assert any(f"[ev:{confirmation.id[:8]}]" in w and "starszy" in w for w in result.data["warnings"])


def test_reading_at_the_same_time_as_sheet_measurement_confirms_it(empty_store, tmp_path):
    """Demo (#51): ostatni wpis kartki DPS jest z tej samej chwili co czas_pomiaru arkusza.

    To potwierdzenie stanu, nie starszy odczyt: wchodzi do źródeł prognozy i nie daje ostrzeżenia „starszy niż arkusz”.
    """
    from fuel_scenario import add_station

    t = (datetime.now() - timedelta(hours=2)).replace(second=0, microsecond=0).astimezone()
    add_station(empty_store)
    for row, gen in enumerate(GENERATORS, start=2):
        add_generator(empty_store, {**gen, "czas_pomiaru": t.isoformat()}, row)
    row = {"data": t.strftime("%Y-%m-%d"), "godzina": t.strftime("%H:%M"), "paliwo_litry": 18.0}
    confirmation = confirm_reading(empty_store, photo(empty_store, [row], tmp_path).event_ids[0], "wójt")

    result = forecast_generators(empty_store)

    dps = next(r for r in result.data["generators"] if r["id"] == "AGR-DPS")
    assert dps["hours_left"] == 6.0
    assert confirmation.id in dps["event_ids"]
    assert not any("starszy" in w for w in result.data["warnings"])
