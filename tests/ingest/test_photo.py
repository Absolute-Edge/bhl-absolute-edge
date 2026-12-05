from pathlib import Path

import pytest

from golab.ingest.excel import ingest_source
from golab.ingest.photo import confirm_reading, ingest_photo
from golab.schemas import Source

AGR_DPS = {
    "id": "AGR-DPS", "obiekt": "DPS Leśna", "node": "dps-lesna", "moc_kw": 8.0, "paliwo_litry": 18.0,
    "pojemnosc_zbiornika_l": 60.0, "spalanie_l_h": 3.0, "krytyczny": True, "mobilny": False,
}


def add_generator(store, value=AGR_DPS, row=4):
    return store.new_event("status", "agregat", value, Source(file="data/gmina/agregaty.xlsx", locator=f"Agregaty!A{row}:I{row}"), "test")


def fake(odczyt):
    return lambda path: odczyt


def row(data="2026-12-05", godzina="08:00", litry=12.0, **extra):
    return {"data": data, "godzina": godzina, "paliwo_litry": litry, **extra}


@pytest.fixture
def photo(tmp_path) -> Path:
    return tmp_path / "kartka1.jpg"


def test_valid_rows_become_unconfirmed_readings_with_source(store, photo):
    add_generator(store)
    odczyt = {"agregat_id": "AGR-DPS", "wiersze": [row(wpisal="Kowalski", pewnosc=0.9), row(godzina="14:30", litry=9.5)]}

    result = ingest_photo(store, photo, fake(odczyt))

    events = store.all(subject="odczyt_zeszytu")
    assert [e.type for e in events] == ["status", "status"]
    assert events[0].value == {
        "agregat_id": "AGR-DPS", "data": "2026-12-05", "godzina": "08:00", "paliwo_litry": 12.0,
        "wpisal": "Kowalski", "pewnosc": 0.9, "odczyt": "zdjecie", "potwierdzone": False,
    }
    assert [e.source.locator for e in events] == ["wiersz 1", "wiersz 2"]
    assert all(e.source.file.endswith("kartka1.jpg") for e in events)
    assert result.event_ids == [e.id for e in events]
    for e in events:
        assert f"[ev:{e.id[:8]}]" in result.summary
    assert "potwierdzenie operatora" in result.summary


def test_ingest_source_routes_photo_to_reader(store, photo, tmp_path):
    add_generator(store)
    odczyt = {"agregat_id": "AGR-DPS", "wiersze": [row()]}

    direct = ingest_photo(store, photo, fake(odczyt))
    routed = ingest_source(store, photo, reader=fake(odczyt))
    upper = ingest_source(store, tmp_path / "KARTKA.PNG", reader=fake(odczyt))

    assert routed.event_ids == direct.event_ids
    assert upper.data["file"].endswith("KARTKA.PNG") and len(upper.event_ids) == 1


def test_null_fuel_is_kept_as_null_with_warning(store, photo):
    add_generator(store)

    result = ingest_photo(store, photo, fake({"agregat_id": "AGR-DPS", "wiersze": [row(litry=None)]}))

    (ev,) = store.all(subject="odczyt_zeszytu")
    assert ev.value["paliwo_litry"] is None
    assert result.event_ids == [ev.id]
    warning = " ".join(result.data["warnings"])
    assert "wiersz 1" in warning and "null" in warning


@pytest.mark.parametrize("litry", [-5, 61])
def test_out_of_range_fuel_is_rejected(store, photo, litry):
    add_generator(store)

    result = ingest_photo(store, photo, fake({"agregat_id": "AGR-DPS", "wiersze": [row(litry=litry)]}))

    assert store.all(subject="odczyt_zeszytu") == []
    assert result.event_ids == []
    assert any(f"wiersz 1: stan paliwa {litry} poza zakresem" in w for w in result.data["warnings"])


@pytest.mark.parametrize(
    ("bad_row", "fragment"),
    [
        (row(data="05.12.2026"), "wiersz 1: nieczytelna data/godzina"),
        (row(godzina="8 rano"), "wiersz 1: nieczytelna data/godzina"),
        ({"data": "2026-12-05", "paliwo_litry": 12.0}, "wiersz 1: brak daty lub godziny, wiersz pominięty"),
    ],
)
def test_bad_date_or_time_skips_row(store, photo, bad_row, fragment):
    add_generator(store)
    odczyt = {"agregat_id": "AGR-DPS", "wiersze": [bad_row, row(godzina="09:00")]}

    result = ingest_photo(store, photo, fake(odczyt))

    assert [e.source.locator for e in store.all(subject="odczyt_zeszytu")] == ["wiersz 2"]
    assert any(fragment in w for w in result.data["warnings"])


def test_unknown_generator_rejects_whole_photo(store, photo):
    add_generator(store)

    result = ingest_photo(store, photo, fake({"agregat_id": "AGR-XYZ", "wiersze": [row()]}))

    assert store.all(subject="odczyt_zeszytu") == []
    assert result.event_ids == []
    assert result.summary.startswith("Odrzucono") and "AGR-XYZ" in result.summary


def test_no_generator_events_at_all_rejects(store, photo):
    result = ingest_photo(store, photo, fake({"agregat_id": "AGR-DPS", "wiersze": [row()]}))

    assert store.all(subject="odczyt_zeszytu") == []
    assert result.summary.startswith("Odrzucono")


def test_ingesting_same_photo_twice_is_idempotent(store, photo):
    add_generator(store)
    odczyt = {"agregat_id": "AGR-DPS", "wiersze": [row(), row(godzina="09:00")]}

    first = ingest_photo(store, photo, fake(odczyt))
    second = ingest_photo(store, photo, fake(odczyt))

    assert second.event_ids == first.event_ids
    assert len(store.all(subject="odczyt_zeszytu")) == 2


def test_confirm_reading_appends_new_event_and_keeps_original(store, photo):
    add_generator(store)
    original = ingest_photo(store, photo, fake({"agregat_id": "AGR-DPS", "wiersze": [row(litry=9.0)]})).event_ids[0]
    before = store.get(original)

    confirmed = confirm_reading(store, original, "  wójt ")

    assert confirmed.id != original
    assert confirmed.subject == "odczyt_zeszytu"
    assert confirmed.source == before.source
    assert confirmed.value == {**before.value, "potwierdzone": True, "potwierdzil": "wójt", "potwierdza": original}
    assert store.get(original) == before
    assert store.get(original).value["potwierdzone"] is False


def test_confirming_twice_raises(store, photo):
    add_generator(store)
    original = ingest_photo(store, photo, fake({"agregat_id": "AGR-DPS", "wiersze": [row()]})).event_ids[0]
    confirm_reading(store, original, "wójt")

    with pytest.raises(ValueError, match="już potwierdzony"):
        confirm_reading(store, original, "wójt")


def test_confirming_a_confirmation_raises(store, photo):
    add_generator(store)
    original = ingest_photo(store, photo, fake({"agregat_id": "AGR-DPS", "wiersze": [row()]})).event_ids[0]
    confirmation = confirm_reading(store, original, "wójt")

    with pytest.raises(ValueError, match="już potwierdzeniem"):
        confirm_reading(store, confirmation.id, "wójt")


@pytest.mark.parametrize("operator", ["", "   "])
def test_confirm_requires_operator(store, photo, operator):
    add_generator(store)
    original = ingest_photo(store, photo, fake({"agregat_id": "AGR-DPS", "wiersze": [row()]})).event_ids[0]

    with pytest.raises(ValueError, match="operatora"):
        confirm_reading(store, original, operator)


def test_confirm_unknown_id_raises(store):
    with pytest.raises(ValueError, match="nieznany odczyt"):
        confirm_reading(store, "0" * 64, "wójt")


def test_confirm_null_fuel_reading_raises(store, photo):
    add_generator(store)
    original = ingest_photo(store, photo, fake({"agregat_id": "AGR-DPS", "wiersze": [row(litry=None)]})).event_ids[0]

    with pytest.raises(ValueError, match="null"):
        confirm_reading(store, original, "wójt")


def test_photo_without_reader_is_not_ingested(store, tmp_path):
    add_generator(store)
    before = len(store.all())
    photo = tmp_path / "KARTKA.PNG"

    result = ingest_source(store, photo)

    assert "#49" in result.summary
    assert result.event_ids == []
    assert len(store.all()) == before


def test_date_and_time_are_stored_zero_padded(store, photo):
    add_generator(store)
    odczyt = {"agregat_id": "AGR-DPS", "wiersze": [row(data="2026-9-1", godzina="8:00")]}

    ingest_photo(store, photo, fake(odczyt))

    (ev,) = store.all(subject="odczyt_zeszytu")
    assert (ev.value["data"], ev.value["godzina"]) == ("2026-09-01", "08:00")
