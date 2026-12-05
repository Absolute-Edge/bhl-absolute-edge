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
    }


def test_full_event_keeps_only_export_keys():
    original = _ev(FULL_VALUE)
    result = filter_for_export(original, _profile())
    export = set(_profile().export)
    assert set(result.value) == export | {"_pochodzi_z"}
    assert len(result.value) == 7
    for key in export:
        assert result.value[key] == original.value[key]
    assert result.value["_pochodzi_z"] == original.id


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
