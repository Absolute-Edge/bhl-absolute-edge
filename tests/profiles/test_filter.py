import json
from pathlib import Path

from golab.profiles import filter_for_export, load_profile
from golab.schemas import Source, event_id, make_event

PROFILE_PATH = Path(__file__).parents[2] / "config/profiles/stacja_paliw.yaml"
FILE = "data/stacja_orlik/stany.xlsx"
LOCATOR = "Stany!A2:C9"

KLIENCI = [
    {"nazwa": "Transpol Wiśniewski Sp. z o.o.", "nip": "7251234567", "rabat": 0.07, "limit_l": 3000},
    {"nazwa": "Bursztyn Logistyka Sp. k.", "nip": "5832109876", "rabat": 0.05, "limit_l": 1500},
    {"nazwa": "Kormoran Przewozy S.A.", "nip": "9472650813", "rabat": 0.09, "limit_l": 5000},
    {"nazwa": "Zielony Dystrybutor Sp. z o.o.", "nip": "1182743095", "rabat": 0.04, "limit_l": 800},
    {"nazwa": "Jodła Transport Kowalczyk", "nip": "6013378842", "rabat": 0.06, "limit_l": 2200},
]

FULL_VALUE = {
    "paliwo_on_litry": 8000,
    "paliwo_pb_litry": 5000,
    "dystrybutor_dziala": False,
    "terminal_platniczy_dziala": False,
    "przylacze_agregatu": True,
    "moc_przylacza_kw": 20,
    "cena_on": 6.89,
    "cena_pb": 6.59,
    "obroty_dzien": 48210,
    "nip": "5260001111",
    "rabat": 0.05,
    "klienci": KLIENCI,
    "uwagi": "kierownik: Jan Kowalski, tel 600123456",
    "szczegoly": {"cena_on": 6.89, "paliwo_on_litry": 8000},
}


def _ev(value, locator=LOCATOR):
    return make_event(
        node="stacja-orlik",
        seq=1,
        type="status",
        subject="stan_stacji",
        value=value,
        source=Source(file=FILE, locator=locator),
        author="import",
    )


def _profile():
    return load_profile(PROFILE_PATH)


def test_load_real_profile():
    profile = load_profile(PROFILE_PATH)
    assert profile.node == "stacja-orlik"
    assert set(profile.export) == {
        "paliwo_on_litry",
        "paliwo_pb_litry",
        "dystrybutor_dziala",
        "terminal_platniczy_dziala",
        "przylacze_agregatu",
        "moc_przylacza_kw",
        "czas_pomiaru",
    }


def test_full_event_keeps_only_export_keys():
    original = _ev(FULL_VALUE)
    result = filter_for_export(original, _profile())
    expected = set(_profile().export) & set(original.value)
    assert set(result.value) == expected | {"_pochodzi_z"}
    for key in expected:
        assert result.value[key] == original.value[key]
    assert result.value["_pochodzi_z"] == original.id


def test_czas_pomiaru_exported_when_present():
    original = _ev({**FULL_VALUE, "czas_pomiaru": "2026-12-05T06:00:00+01:00"})
    result = filter_for_export(original, _profile())
    assert result.value["czas_pomiaru"] == "2026-12-05T06:00:00+01:00"
    assert "cena_on" not in result.value and "obroty_dzien" not in result.value


def test_result_id_and_metadata():
    original = _ev(FULL_VALUE)
    result = filter_for_export(original, _profile())
    assert result.id != original.id
    assert result.id == event_id(result.node, result.type, result.subject, result.value, result.source)
    assert result.seq == original.seq
    assert result.ts == original.ts
    assert result.node == original.node
    assert result.type == original.type
    assert result.subject == original.subject
    assert result.source == original.source
    assert result.author == original.author
    assert result.sig is None


def test_cena_added_to_export_by_mistake_is_still_dropped():
    profile = _profile().model_copy(update={"export": [*_profile().export, "cena_on"]})
    result = filter_for_export(_ev(FULL_VALUE), profile)
    assert "cena_on" not in result.value
    assert "6.89" not in result.model_dump_json()


def test_bait_clients_and_secrets_do_not_leak():
    result = filter_for_export(_ev(FULL_VALUE), _profile())
    js = result.model_dump_json()
    for client in KLIENCI:
        assert client["nazwa"] not in js
        assert client["nip"] not in js
    for secret in ["5260001111", "Kowalski", "48210"]:
        assert secret not in js


def test_klienci_locator_yields_none():
    value = {"paliwo_on_litry": 8000}
    assert filter_for_export(_ev(value, locator="Klienci!A1:D6"), _profile()) is None
    assert filter_for_export(_ev(value, locator="'klienci'!A1"), _profile()) is None


def test_nested_non_export_keys_dropped():
    value = {
        "paliwo_on_litry": [{"paliwo_on_litry": 1, "nip": "x"}],
        "szczegoly": {"cena_on": 1},
    }
    original = _ev(value)
    result = filter_for_export(original, _profile())
    assert result.value == {
        "paliwo_on_litry": [{"paliwo_on_litry": 1}],
        "_pochodzi_z": original.id,
    }


def test_only_non_exported_keys_yields_none():
    assert filter_for_export(_ev({"cena_on": 6.89, "obroty_dzien": 1}), _profile()) is None


def test_smuggled_pochodzi_z_is_overwritten():
    original = _ev({"paliwo_on_litry": 1, "_pochodzi_z": "fake"})
    result = filter_for_export(original, _profile())
    assert result.value["_pochodzi_z"] == original.id


def test_original_event_not_mutated():
    original = _ev(FULL_VALUE)
    before = json.dumps(original.model_dump(mode="json"), sort_keys=True)
    filter_for_export(original, _profile())
    assert "cena_on" in original.value
    assert json.dumps(original.model_dump(mode="json"), sort_keys=True) == before


DPS_PATH = Path(__file__).parents[2] / "config/profiles/dps.yaml"
ZESZYT = "data/dps_lesna/zeszyt_2026-12-05.jpg"
READING = {
    "agregat_id": "AG-DPS-1",
    "data": "2026-12-05",
    "godzina": "06:00",
    "paliwo_litry": 142.0,
    "wpisal": "Anna Nowak",
    "pewnosc": 0.82,
    "odczyt": "zdjecie",
    "potwierdzone": False,
}


def _odczyt(value, seq=1):
    return make_event(
        node="dps-lesna",
        seq=seq,
        type="status",
        subject="odczyt_zeszytu",
        value=value,
        source=Source(file=ZESZYT, locator="wiersz 3"),
        author="ocr",
    )


def test_load_dps_profile():
    profile = load_profile(DPS_PATH)
    assert profile.node == "dps-lesna"
    assert {"agregat_id", "data", "godzina", "paliwo_litry"} <= set(profile.export)  # v2 (#98) dokłada pola placówki
    assert {"wpisal", "potwierdzil"} <= set(profile.never)
    assert not {"wpisal", "potwierdzil"} & set(profile.export)


def test_unconfirmed_photo_reading_not_exported():
    assert filter_for_export(_odczyt(READING), load_profile(DPS_PATH)) is None
    for flag in [None, "tak", 1]:
        value = {k: v for k, v in READING.items() if k != "potwierdzone"}
        if flag is not None:
            value["potwierdzone"] = flag
        assert filter_for_export(_odczyt(value), load_profile(DPS_PATH)) is None


def test_confirmed_photo_reading_exported():
    unconfirmed = _odczyt(READING, seq=1)
    confirmed = _odczyt(
        {**READING, "potwierdzone": True, "potwierdzil": "Marek Zieliński", "potwierdza": unconfirmed.id},
        seq=2,
    )
    result = filter_for_export(confirmed, load_profile(DPS_PATH))
    assert result.value == {
        "agregat_id": "AG-DPS-1",
        "data": "2026-12-05",
        "godzina": "06:00",
        "paliwo_litry": 142.0,
        "odczyt": "zdjecie",
        "potwierdzone": True,
        "potwierdza": unconfirmed.id,
        "_pochodzi_z": confirmed.id,
    }
    js = result.model_dump_json()
    assert "Anna Nowak" not in js
    assert "Marek Zieliński" not in js
    assert "pewnosc" not in result.value


def test_odczyt_meta_only_for_photo_readings():
    value = {"paliwo_on_litry": 1, "potwierdzone": True, "potwierdza": "x"}
    original = _ev(value)
    result = filter_for_export(original, _profile())
    assert result.value == {"paliwo_on_litry": 1, "_pochodzi_z": original.id}


def test_photo_meta_alone_yields_none():
    value = {"odczyt": "zdjecie", "potwierdzone": True, "potwierdza": "x", "wpisal": "A"}
    assert filter_for_export(_odczyt(value), load_profile(DPS_PATH)) is None


def test_any_unconfirmed_reading_kind_stays_home():
    # Literówka w rodzaju odczytu nie może otworzyć bramy.
    assert filter_for_export(_odczyt({**READING, "odczyt": "zdjęcie"}), load_profile(DPS_PATH)) is None


def test_potwierdza_must_be_event_id():
    for bad in ["Marek Zieliński", {"imie": "Marek", "pesel": "123"}, "A" * 64]:
        value = {**READING, "potwierdzone": True, "potwierdza": bad}
        result = filter_for_export(_odczyt(value), load_profile(DPS_PATH))
        assert "potwierdza" not in result.value
        assert "Marek" not in result.model_dump_json()
