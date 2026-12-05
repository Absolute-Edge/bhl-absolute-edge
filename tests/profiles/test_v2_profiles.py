import json
from pathlib import Path

import pytest

from golab.profiles import filter_for_export, load_profile
from golab.schemas import Source, make_event

V2 = ["apteka", "sklep", "wodociag", "firma_sprzet", "rolnik", "dps"]
PROFILES_DIR = Path(__file__).parents[2] / "config/profiles"

COMMON_NEVER = [
    "wpisal", "potwierdzil", "pesel", "nazwisko", "imie", "imie_nazwisko", "telefon", "email", "adres", "nip",
    "cena", "ceny", "obroty", "klienci", "rabat", "marza", "utarg", "rezerwa_wlasna", "zobowiazania", "stan",
    "uzasadnienie", "uwagi",
]

BAIT = {
    "cena": 6.89,
    "ceny": {"woda": 2.5},
    "obroty": 48210,
    "klienci": [{"nazwa": "Kowalski Sp. z o.o.", "nip": "7251234567"}],
    "pesel": "85010112345",
    "nazwisko": "Kowalski",
    "imie": "Jan",
    "wpisal": "Anna Nowak",
    "telefon": "600123456",
    "nip": "5260001111",
    "rezerwa_wlasna": 900,
    "zobowiazania": 300,
    "stan": 2700,
    "uzasadnienie": "pani Zofia Wiśniewska, leżąca",
    "uwagi": "kierownik Jan Kowalski",
}
LEAK_STRINGS = ["Kowalski", "85010112345", "Anna Nowak", "600123456", "5260001111", "7251234567", "Wiśniewska", "48210", "6.89"]

CASES = [
    ("status", "stan_placowki", {"prad_z_sieci": False, "czas_pomiaru": "2026-12-06T07:30:00+01:00"}),
    ("status", "zapas", {"zasob": "woda", "ilosc": 120, "jm": "m3", "zuzycie_na_h": 20, "krytyczny": True}),
    (
        "offer",
        "oferta",
        {"zasob": "woda butelkowana", "ilosc_oferowana": 1500, "jm": "l", "dostepne_do": "2026-12-06T16:00:00+01:00", "warunki": "odbior wlasny"},
    ),
    ("need", "potrzeba", {"kategoria": "agregat", "moc_kw_min": 25, "termin": "2026-12-06T12:40:00+01:00"}),
    ("resource", "pojazd", {"id": "BECZ-1", "rodzaj": "beczkowoz", "ladownosc": 5000, "jm": "l", "baza": "gosp-brzozowa"}),
]


def _profile(name):
    return load_profile(PROFILES_DIR / f"{name}.yaml")


def _event(node, typ, subject, value):
    return make_event(
        node=node,
        seq=1,
        type=typ,
        subject=subject,
        value=value,
        source=Source(file="data/test/zrodlo.xlsx", locator="A1"),
        author="import",
    )


@pytest.mark.parametrize("name", V2)
def test_profile_loads_and_lists_are_disjoint(name):
    profile = _profile(name)
    assert set(profile.export) & set(profile.never) == set()
    assert set(COMMON_NEVER) <= set(profile.never)


def test_nodes_unique_across_all_profiles():
    nodes = [load_profile(path).node for path in PROFILES_DIR.glob("*.yaml")]
    assert len(nodes) == len(set(nodes))


@pytest.mark.parametrize("name", V2)
def test_zero_leaks(name):
    profile = _profile(name)
    for typ, subject, payload in CASES:
        original = _event(profile.node, typ, subject, {**payload, **BAIT})
        result = filter_for_export(original, profile)
        assert result is not None, (name, subject)
        for key in BAIT:
            assert key not in result.value, (name, subject, key)
        dumped = json.dumps(result.value, ensure_ascii=False)
        for leak in LEAK_STRINGS:
            assert leak not in dumped, (name, subject, leak)
        for key in payload:
            assert key in result.value, (name, subject, key)


def test_dps_keeps_head_counts_and_drops_residents():
    profile = _profile("dps")
    value = {
        "ludzie": 38,
        "ludzie_lezacy": 4,
        "wolne_miejsca": 2,
        "mieszkancy": [{"nazwisko": "Nowak", "pesel": "40010112345"}],
    }
    result = filter_for_export(_event(profile.node, "status", "stan_placowki", value), profile)
    assert result.value["ludzie"] == 38
    assert result.value["ludzie_lezacy"] == 4
    assert result.value["wolne_miejsca"] == 2
    assert "mieszkancy" not in result.value
    dumped = json.dumps(result.value, ensure_ascii=False)
    assert "Nowak" not in dumped
    assert "40010112345" not in dumped
