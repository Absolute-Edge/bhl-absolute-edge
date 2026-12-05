"""#144 advise(): porady liczone przez kod (co, dlaczego, jeśli nic, założenia, ryzyko, źródła)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from golab.logistics.plan import approve_operational_plan, propose_operational_plan
from golab.planning.advice import advise, needs_and_offers
from golab.planning.situation import _clock
from test_situation import NOW, add, lesna, registry, zapas  # noqa: F401 (lesna to fixture)

KEYS = {"rodzaj", "node", "co", "dlaczego", "jesli_nic", "zalozenia", "ryzyko", "zrodla", "termin_min", "termin_max",
        "ludzie", "klasa"}


def porady(store):
    return advise(store, NOW).data["porady"]


def one(store, rodzaj, node=None):
    found = [p for p in porady(store) if p["rodzaj"] == rodzaj and (node is None or p["node"] == node)]
    assert len(found) == 1, [(p["rodzaj"], p["node"]) for p in porady(store)]
    return found[0]


def agregat(store, gid, node, moc, mobilny, litry=40.0, spalanie=4.0):
    value = {"id": gid, "obiekt": gid, "node": node, "moc_kw": moc, "paliwo_litry": litry,
             "pojemnosc_zbiornika_l": 100.0, "spalanie_l_h": spalanie, "krytyczny": not mobilny, "mobilny": mobilny}
    return add(store, "gmina", "agregat", value)


def droga(store, od, do, minuty):
    return add(store, "gmina", "droga", {"od": od, "do": do, "odcinek": f"{od}-{do}", "czas_min": minuty,
                                         "stan": "przejezdna"}, measured=None)


def potrzeba(store, node, termin_h, **value):
    return add(store, node, "potrzeba", {"termin": (NOW + timedelta(hours=termin_h)).isoformat(), **value}, type="need")


def oferta(store, node, **value):
    return add(store, node, "oferta", value, type="offer")


@pytest.fixture
def teren(empty_store):
    """Wodociąg chce agregatu ≥ 25 kW, apteka ≥ 1 kW i traci chłód, DPS ma własny agregat na długo."""
    s = empty_store
    for fid, klasa, ludzie, typ in [("wodociag", "A", 800, "wodociag"), ("apteka", "B", 60, "apteka"),
                                    ("dps", "A", 38, "dps"), ("budowlana", "C", 0, "firma"), ("osp", "C", 0, "osp")]:
        registry(s, fid, klasa, ludzie, typ=typ, nazwa=fid.capitalize())
    zapas(s, "wodociag", "Z1", ilosc=300.0, zuzycie_na_h=100.0, jm="m3")  # teraz + 2 h
    potrzeba(s, "wodociag", 3, kategoria="agregat", ilosc=1.0, jm="szt", moc_kw_min=25.0)
    zapas(s, "apteka", "chlod", autonomia_h=4.0)  # teraz + 3 h
    zapas(s, "apteka", "insulina", krytyczny=False, ilosc=60.0, jm="op.")
    potrzeba(s, "apteka", 3, kategoria="agregat", ilosc=1.0, jm="szt", moc_kw_min=1.0)
    agregat(s, "AGR-DPS", "dps", 8.0, mobilny=False, litry=30.0, spalanie=3.0)  # teraz + 9 h
    agregat(s, "AGR-ZK", "gmina", 30.0, mobilny=True)
    agregat(s, "AGR-OSP", "osp", 12.0, mobilny=True)
    oferta(s, "budowlana", zasob="agregat", ilosc_oferowana=1.0, jm="szt", moc_kw=30.0,
           dostepne_do=(NOW + timedelta(hours=5)).isoformat())
    for od, do, m in [("gmina", "wodociag", 10), ("budowlana", "wodociag", 5), ("gmina", "apteka", 15),
                      ("osp", "apteka", 10), ("apteka", "dps", 20), ("gmina", "osp", 5)]:
        droga(s, od, do, m)
    return s


def test_cause_comes_first_with_what_happens_if_nothing_is_done(lesna):
    first = porady(lesna)[0]

    assert first["rodzaj"] == "przyczyna" and first["node"] == "stacja-orlik"
    assert first["co"].startswith("Uruchom dystrybutor")
    assert "nie zatankujesz" in first["jesli_nic"] and first["zrodla"]


def test_offer_lands_on_its_item_with_reason_for_rejected_ones(teren):
    wod = one(teren, "skutek", "wodociag")

    assert "agregat budowlana (30 kW)" in wod["co"] and "przyjazd" in wod["co"]
    assert "AGR-OSP" in wod["dlaczego"] and "12 kW < 25 kW" in wod["dlaczego"]
    assert any("dostępny do" in r for r in wod["ryzyko"])


def test_second_need_gets_the_nearest_remaining_generator(teren):
    assert "agregat AGR-OSP (12 kW)" in one(teren, "skutek", "apteka")["co"]


def test_need_without_offer_is_advice_to_search(teren):
    potrzeba(teren, "osp", 6, kategoria="ON", ilosc=50.0, jm="l")
    oferta(teren, "budowlana", zasob="ON", jm="l")  # bez ilosc_oferowana: pomijamy, nie zgadujemy

    p = one(teren, "brak_oferty", "osp")

    assert "ON" in p["co"] and "brak ofert" in p["dlaczego"] and p["zrodla"]


def test_needs_and_offers_skip_offers_without_offered_amount(teren):
    oferta(teren, "budowlana", zasob="ON", jm="l")
    oferta(teren, "osp", zasob="ON", jm="l", ilosc_oferowana=0.0)

    _, offers, _ = needs_and_offers(teren, NOW)

    assert [o["node"] for o in offers if o["zasob"] == "ON"] == ["osp"]  # 0 to brak nadwyżki, nie brak danych
    assert {o["zasob"] for o in offers} >= {"agregat AGR-ZK", "agregat AGR-OSP"}


def test_chilled_goods_move_to_facility_whose_generator_outlasts_the_cold(teren):
    p = one(teren, "przeniesienie", "apteka")

    assert p["co"] == "Przenieś z Apteka do Dps zapasy wymagające chłodu: insulina (60 op.)"
    assert "AGR-DPS" in p["dlaczego"] and "60 op." in p["jesli_nic"]
    assert any("lodówk" in z for z in p["zalozenia"]) and any("20 min" in z for z in p["zalozenia"])


def test_no_move_when_no_generator_outlasts_the_cold(teren):
    agregat(teren, "AGR-DPS", "dps", 8.0, mobilny=False, litry=3.0, spalanie=3.0)  # nowszy wiersz: 1 h od pomiaru

    assert not [p for p in porady(teren) if p["rodzaj"] == "przeniesienie"]


def test_unknown_gets_patrol_or_channel(lesna):
    p = one(lesna, "brak_danych", "dps-lesna")

    assert "patrol" in p["co"] and "7" in p["dlaczego"]


def test_blocked_without_connector_needs_electrician_without_inventing(lesna):
    p = one(lesna, "blokada", "stacja-bor")

    assert "elektryka lub agregat z rozdzielnią" in p["co"]


def test_every_advice_is_complete_and_sourced(teren, lesna):
    for store in (teren, lesna):
        for p in porady(store):
            assert set(p) >= KEYS and p["co"] and p["zrodla"], p


def test_advise_does_not_write_to_the_log(teren):
    before = len(teren.all())

    result = advise(teren, NOW)

    assert len(teren.all()) == before and result.event_ids
    assert result.summary.startswith("Porady:") and "1. " in result.summary and "[ev:" in result.summary


def on_to_dps_by_truck(store):
    """ON z firmy do DPS: wprost 50 min, ale beczkowóz z OSP najpierw jedzie po paliwo (20 min) i stoi przy załadunku."""
    potrzeba(store, "dps", 6, kategoria="ON", ilosc=40.0, jm="l")
    oferta(store, "budowlana", zasob="ON", ilosc_oferowana=80.0, jm="l")
    add(store, "osp", "pojazd", {"id": "BECZ-1", "baza": "osp", "ladownosc": 5000.0, "jm": "l",
                                 "dostepny_od": NOW.isoformat()}, type="resource", measured=None)
    return propose_operational_plan(store, NOW).data["plan"]


def on_advice(store):
    return next(p for p in porady(store) if p["node"] == "dps" and "ON z budowlana" in p["co"])


def test_approved_plan_gives_arrival_and_vehicle_from_its_route(teren):
    plan = on_to_dps_by_truck(teren)
    approve_operational_plan(teren, plan["id"], "wojt")
    w_planie = next(p for p in plan["przydzialy"] if p["zasob"] == "ON")

    p = on_advice(teren)

    assert w_planie["pojazd"] == "BECZ-1" and f"przyjazd {_clock(w_planie['przyjazd'])} (BECZ-1)" in p["co"]
    assert any(plan["id"] in z for z in p["zalozenia"])
    assert not [r for q in porady(teren) for r in q["ryzyko"] if "poza zatwierdzonym" in r]  # agregaty też w planie


def test_proposed_plan_does_not_change_advice(teren):
    on_to_dps_by_truck(teren)

    p = on_advice(teren)

    assert "BECZ-1" not in p["co"] and not any("PLAN-" in z for z in p["zalozenia"])


def test_assignment_outside_approved_plan_is_a_risk(teren):
    approve_operational_plan(teren, on_to_dps_by_truck(teren)["id"], "wojt")
    potrzeba(teren, "osp", 6, kategoria="woda", ilosc=10.0, jm="l")
    oferta(teren, "budowlana", zasob="woda", ilosc_oferowana=100.0, jm="l")

    p = next(p for p in porady(teren) if p["node"] == "osp")

    assert any("poza zatwierdzonym planem" in r for r in p["ryzyko"])
