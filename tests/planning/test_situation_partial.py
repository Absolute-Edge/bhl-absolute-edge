"""#141: obraz sytuacji przy częściowych danych (do gminy dotarła tylko część placówek)."""

from __future__ import annotations

from datetime import timedelta

from golab.planning.situation import situation_overview, situation_snapshot
from test_situation import NOW, add, depends, registry, water, zapas  # noqa: F401 (water to fixture)


def snap(store):
    return situation_snapshot(store, NOW)


def item(store, node):
    return next(it for it in snap(store)["kolejka"] if it["node"] == node)


def test_freshness_skips_facilities_we_do_not_expect_reports_from(empty_store):
    registry(empty_store, "osiedle", "B", 800, oczekiwany_h=None)
    registry(empty_store, "dps", "A", 38)

    swiezosc = {w["node"]: w["stan"] for w in snap(empty_store)["swiezosc"]}

    assert swiezosc == {"dps": "nigdy"}  # od osiedla nie oczekujemy meldunków, więc to nie „? nigdy”


def test_freshness_shows_unexpected_facility_once_it_reports(empty_store):
    registry(empty_store, "szpital", "A", 120, oczekiwany_h=None)
    zapas(empty_store, "szpital", "ON", ilosc=50.0, zuzycie_na_h=10.0, jm="l")

    swiezosc = {w["node"]: w for w in snap(empty_store)["swiezosc"]}

    assert swiezosc["szpital"]["stan"] == "ok" and swiezosc["szpital"]["wiek_min"] == 60


def agregat(store, gid, node, litry, spalanie):
    value = {"id": gid, "obiekt": node, "node": node, "moc_kw": 20.0, "paliwo_litry": litry,
             "pojemnosc_zbiornika_l": 200.0, "spalanie_l_h": spalanie, "krytyczny": True, "mobilny": False}
    return add(store, "gmina", "agregat", value)


def test_graph_cause_names_upstream_facility_from_registry(empty_store):
    registry(empty_store, "stacja", "B", 0, nazwa="Stacja paliw Orlik")
    registry(empty_store, "wodociag", "B", 0, nazwa="Wodociąg gminny")
    registry(empty_store, "osiedle", "B", 1200, oczekiwany_h=None, nazwa="Osiedle Leśne")
    zapas(empty_store, "wodociag", "Z9", ilosc=10.0, zuzycie_na_h=10.0, jm="m3")  # własny termin wcześniej niż AGR
    agregat(empty_store, "AGR", "wodociag", 60.0, 10.0)
    depends(empty_store, "stacja", "AGR", rodzaj="paliwo")
    depends(empty_store, "AGR", "osiedle", rodzaj="prad")

    agr = item(empty_store, "AGR")

    assert agr["czynnosc"] == "Dowieź paliwo do AGR (skąd: Stacja paliw Orlik)"


def test_graph_cause_effect_says_who_loses_function_not_that_root_runs_out(water):
    z = item(water, "Z")

    assert z["czynnosc"] == "Uruchom POMPA (zasila Z)"
    assert z["skutek"].startswith("bez Z funkcję tracą: apteka, osiedle")
    assert "860 osób" in z["skutek"]


def test_receivers_fold_into_owner_item_of_the_same_generator(empty_store):
    """Agregat wodociągu kończy się sam (własny termin) i od niego zależy osiedle: jedna pozycja, a nie dwie."""
    registry(empty_store, "stacja", "B", 0, nazwa="Stacja paliw Orlik")
    registry(empty_store, "wodociag", "B", 0, nazwa="Wodociąg gminny")
    registry(empty_store, "osiedle", "B", 1200, oczekiwany_h=None, nazwa="Osiedle Leśne")
    registry(empty_store, "dps", "A", 38, nazwa="DPS Leśna")
    agregat(empty_store, "AGR-P3", "wodociag", 30.0, 10.0)  # ok. teraz + 2 h
    zapas(empty_store, "dps", "chleb", ilosc=100.0, zuzycie_na_h=1.0, jm="szt")  # dps meldował, termin daleki
    depends(empty_store, "stacja", "AGR-P3", rodzaj="paliwo")
    for od, do, bufor in [("AGR-P3", "P3", 0), ("P3", "osiedle", 5), ("P3", "dps", 5)]:
        depends(empty_store, od, do, rodzaj="woda", bufor_h=bufor)

    kolejka = snap(empty_store)["kolejka"]
    wod = item(empty_store, "wodociag")

    assert "AGR-P3" not in [it["node"] for it in kolejka] and "osiedle" not in [it["node"] for it in kolejka]
    assert wod["przyczyna"] is True and "osiedle" in wod["odblokowuje"]
    assert wod["ludzie"] == 1238 and wod["klasa"] == "A"  # osiedle i DPS zależą od agregatu wodociągu
    assert wod["termin_min"] < (NOW + timedelta(hours=3)).isoformat()  # własny termin agregatu, wcześniejszy
    assert "Stacja paliw Orlik" in wod["czynnosc"]
    assert "dotyczy 0 osób" not in wod["skutek"] and "Osiedle Leśne" in wod["skutek"]


def test_people_are_whole_numbers_and_resource_names_are_polish(empty_store):
    registry(empty_store, "apteka", "A", 60.0, nazwa="Apteka")
    zapas(empty_store, "apteka", "chlod", autonomia_h=4.5)

    apteka = item(empty_store, "apteka")

    assert apteka["ludzie"] == 60 and isinstance(apteka["ludzie"], int)
    assert "60 osób" in apteka["skutek"] and "60.0" not in apteka["skutek"]
    assert "chłód" in apteka["skutek"] and "chłód" in apteka["czynnosc"] and "chlod" not in apteka["skutek"]


def test_deadline_without_spread_is_one_clock_time(empty_store):
    registry(empty_store, "apteka", "A", 60, nazwa="Apteka")
    zapas(empty_store, "apteka", "chlod", autonomia_h=4.5)

    apteka = item(empty_store, "apteka")
    summary = situation_overview(empty_store, NOW).summary

    assert "skończy się o " in apteka["skutek"] and " między " not in apteka["skutek"]
    hhmm = apteka["skutek"].split("skończy się o ")[1][:5]
    assert f"termin {hhmm};" in summary and f"{hhmm}–{hhmm}" not in summary


def test_facility_without_people_does_not_say_zero_people(empty_store):
    registry(empty_store, "magazyn", "C", 0, nazwa="Magazyn")
    zapas(empty_store, "magazyn", "ON", ilosc=30.0, zuzycie_na_h=10.0, jm="l")

    assert "osób" not in item(empty_store, "magazyn")["skutek"]


def test_freshness_counts_from_measurement_not_from_import_of_needs(empty_store):
    registry(empty_store, "dps", "A", 38)
    zapas(empty_store, "dps", "paliwo", measured=NOW - timedelta(hours=7), autonomia_h=4.0)
    add(empty_store, "dps", "potrzeba", {"kategoria": "ON", "ilosc": 40.0, "jm": "l"}, type="need", measured=None)

    swiezosc = {w["node"]: w for w in snap(empty_store)["swiezosc"]}

    assert swiezosc["dps"]["stan"] == "stare" and swiezosc["dps"]["wiek_min"] == 420


def test_freshness_falls_back_to_import_time_without_any_measurement(empty_store):
    registry(empty_store, "sklep", "C", 0)
    add(empty_store, "sklep", "oferta", {"zasob": "woda", "ilosc_oferowana": 100.0, "jm": "l"}, type="offer",
        measured=None)

    assert {w["node"]: w["stan"] for w in snap(empty_store)["swiezosc"]} == {"sklep": "ok"}
