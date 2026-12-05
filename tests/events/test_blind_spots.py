from datetime import UTC, datetime, timedelta

from golab.events.blind_spots import find_blind_spots
from golab.events.store import EventStore
from golab.schemas import EventType, Source, make_event

NOW = datetime.now(UTC)


def register(store, fid, row, **fields):
    return store.new_event(
        EventType.status,
        "placowka_rejestr",
        {"id": fid, **fields},
        Source(file="data/gmina_v2/placowki.xlsx", locator=f"Placowki!A{row}:J{row}"),
        "ingest_source",
    )


def report(store, node, subject, value, seq=1, ts=None):
    ev = make_event(
        node, seq, EventType.status, subject, value,
        Source(file=f"data/gmina_v2/placowki/{node}.xlsx", locator="Stany!A2:D9"),
        "ingest_source", ts=ts,
    )
    store.append(ev)
    return ev


def ago(hours):
    return (NOW - timedelta(hours=hours)).isoformat()


def test_fresh_facility_is_not_a_blind_spot(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    register(store, "dps-lesna", 2, oczekiwany_meldunek_h=6.0, kanal_kontaktu="radio")
    report(store, "dps-lesna", "stan_placowki", {"czas_pomiaru": ago(1)})
    result = find_blind_spots(store, now=NOW)
    assert result.data["niewiedza"] == []
    assert result.data["oczekiwane"] == 1
    assert "Wszystkie" in result.summary


def test_stale_facility_cites_registry_and_report(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    reg = register(store, "dps-lesna", 2, oczekiwany_meldunek_h=6.0, kanal_kontaktu="radio")
    rep = report(store, "dps-lesna", "stan_placowki", {"czas_pomiaru": ago(7)})
    result = find_blind_spots(store, now=NOW)
    [item] = result.data["niewiedza"]
    assert item["rodzaj"] == "stare"
    assert item["wiek_h"] == 7.0
    assert item["pomiar"] is True
    assert item["akcja_typ"] == "radio"
    assert item["zrodla"] == ["ev:" + reg.id[:8], "ev:" + rep.id[:8]]
    assert {reg.id, rep.id} <= set(result.event_ids)


def test_stale_by_load_time_is_marked_unmeasured(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    register(store, "dps-lesna", 2, oczekiwany_meldunek_h=6.0, kanal_kontaktu="radio")
    report(store, "dps-lesna", "stan_placowki", {"ludzie": 38.0}, ts=NOW - timedelta(hours=8))
    [item] = find_blind_spots(store, now=NOW).data["niewiedza"]
    assert item["rodzaj"] == "stare"
    assert item["pomiar"] is False


def test_never_reported_facility_goes_by_patrol_without_channel(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    register(store, "kpp", 3, oczekiwany_meldunek_h=24.0)
    result = find_blind_spots(store, now=NOW)
    [item] = result.data["niewiedza"]
    assert item["rodzaj"] == "nigdy"
    assert item["wiek_h"] is None
    assert item["ostatni"] is None
    assert item["akcja_typ"] == "patrol"
    assert "nigdy" in result.summary


def test_missing_critical_field_is_question_mark_not_zero(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    register(store, "wodociag", 4, oczekiwany_meldunek_h=6.0)
    report(store, "wodociag", "zapas", {"zasob": "Z2", "jm": "m3", "krytyczny": True, "czas_pomiaru": ago(0.5)})
    [item] = find_blind_spots(store, now=NOW).data["niewiedza"]
    assert item["rodzaj"] == "brak_pola"
    assert item["pole"] == "ilosc"
    assert "Z2" in item["opis"] and "?" in item["opis"]


def test_per_subject_threshold_applies_to_zapas_only(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    register(store, "wodociag", 4, oczekiwany_meldunek_h=6.0)
    report(store, "wodociag", "zapas", {"zasob": "Z1", "ilosc": 100.0, "krytyczny": True, "czas_pomiaru": ago(4)}, seq=1)
    report(store, "wodociag", "stan_placowki", {"czas_pomiaru": ago(4)}, seq=2)
    [item] = find_blind_spots(store, now=NOW).data["niewiedza"]
    assert item["subject"] == "zapas"
    assert item["prog_h"] == 3.0


def test_report_without_registry_is_not_all_clear(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    report(store, "dps-lesna", "stan_placowki", {"czas_pomiaru": ago(1)})
    result = find_blind_spots(store, now=NOW)
    assert result.data["niewiedza"] == []
    assert "Brak rejestru" in result.summary
    assert "Wszystkie" not in result.summary


def test_foreign_registry_row_is_ignored_with_warning(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    store.append(
        make_event(
            "stacja-orlik", 1, EventType.status, "placowka_rejestr", {"id": "orlik-obca", "klasa": "A"},
            Source(file="x", locator="y"), "obcy",
        )
    )
    result = find_blind_spots(store, now=NOW)
    assert result.data["oczekiwane"] == 0
    assert result.data["niewiedza"] == []
    assert any("stacja-orlik" in w for w in result.data["ostrzezenia"])


def test_class_a_comes_before_class_c(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    register(store, "kpp-c", 2, klasa="C", oczekiwany_meldunek_h=24.0)
    register(store, "dps-a", 3, klasa="A", oczekiwany_meldunek_h=24.0)
    nodes = [it["node"] for it in find_blind_spots(store, now=NOW).data["niewiedza"]]
    assert nodes == ["dps-a", "kpp-c"]


def test_registry_row_without_expected_interval_is_not_expected(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    register(store, "os-rynek", 2)
    register(store, "os-lesne", 3, oczekiwany_meldunek_h=None)
    register(store, "szkola-2", 4, oczekiwany_meldunek_h=" ")
    result = find_blind_spots(store, now=NOW)
    assert result.data["niewiedza"] == []
    assert result.data["oczekiwane"] == 0
    assert "Wszystkie" not in result.summary


def test_stock_reported_as_autonomy_has_no_missing_quantity(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    register(store, "apteka-lipowa", 2, oczekiwany_meldunek_h=6.0)
    report(store, "apteka-lipowa", "zapas",
           {"zasob": "chlod", "autonomia_h": 4.0, "krytyczny": True, "czas_pomiaru": ago(0.5)})
    result = find_blind_spots(store, now=NOW)
    assert result.data["niewiedza"] == []
    assert result.data["ostrzezenia"] == []
