"""#183 plan_effect: co działania planu zmieniają w terminach (przed → po), liczone kodem, z ev:."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from v2_store import build_v2

from golab.planning.effect import plan_effect

H = timedelta(hours=1)


@pytest.fixture
def v2(tmp_path):
    store, teraz = build_v2(tmp_path)
    yield store, teraz
    store.close()


def agregat(od, do, teraz, moc=30.0, za_h=0.5):
    return {"zasob": "agregat", "od": od, "do": do, "ilosc": 1, "jm": "szt", "moc_kw": moc,
            "przyjazd": (teraz + za_h * H).isoformat(), "zrodla": ["ev:aaaaaaaa"]}


def paliwo(do, litry, teraz, za_h=1.0):
    return {"zasob": "ON", "od": "budowlana-polna", "do": do, "ilosc": litry, "jm": "l", "moc_kw": None,
            "przyjazd": (teraz + za_h * H).isoformat(), "zrodla": ["ev:bbbbbbbb"]}


def plan(*przydzialy):
    return {"id": "PLAN-test", "status": "proposed", "przydzialy": list(przydzialy)}


def by_id(rows):
    return {r["id"]: r for r in rows}


def at(iso):
    return datetime.fromisoformat(iso) if iso else None


def test_generator_for_water_station_saves_z1_dependents(v2):
    store, teraz = v2
    res = plan_effect(store, plan(agregat("budowlana-polna", "wodociag", teraz)), teraz)

    d = res.data["dzialania"][0]
    rows = by_id(d["wezly"])
    for n in ("Z1", "os-rynek", "szkola-2"):
        assert at(rows[n]["termin_przed"]) == teraz + timedelta(hours=3, minutes=51)
        assert rows[n]["termin_po"] is None
    assert d["ludzie"] >= 950
    assert "AGR-P3" not in rows  # agregat dla SUW-1 nie tankuje pompowni P3
    assert all(z.startswith("ev:") for r in d["wezly"] for z in r["zrodla"])
    assert "ev:aaaaaaaa" in d["zrodla"]


def test_fuel_delivery_extends_generator_by_litres_over_burn(v2):
    store, teraz = v2
    res = plan_effect(store, plan(paliwo("dps-lesna", 40.0, teraz)), teraz)

    d = res.data["dzialania"][0]
    zasob = d["zasoby"][0]
    assert zasob["zasob"] == "paliwo AGR-DPS"
    przed, po = at(zasob["termin_przed"]), at(zasob["termin_po"])
    assert 10 * H < po - przed < 16 * H  # 40 l / 3 l/h ≈ 13 h, z rozrzutem zużycia
    dps = by_id(d["wezly"])["dps-lesna"]
    # DPS zyskuje tylko do wody z Z2 (pompownia P3), więc nowy termin to ten z grafu, nie +13 h.
    assert at(dps["termin_przed"]) == teraz + timedelta(hours=4, minutes=15)
    assert at(dps["termin_po"]) == teraz + timedelta(hours=7, minutes=21)
    assert dps["przyczyna_po"][-2:] == ["Z2", "dps-lesna"]


def test_arrival_after_deadline_changes_nothing_and_says_so(v2):
    store, teraz = v2
    res = plan_effect(store, plan(paliwo("dps-lesna", 40.0, teraz, za_h=6)), teraz)

    d = res.data["dzialania"][0]
    assert d["wezly"] == [] and d["zasoby"][0]["spozniony"] is True
    assert "po terminie" in res.summary


def test_whole_plan_combines_actions(v2):
    store, teraz = v2
    p = plan(agregat("budowlana-polna", "wodociag", teraz), agregat("osp-lesna", "apteka-lipowa", teraz, moc=12.0))
    res = plan_effect(store, p, teraz)

    # Osobno apteka i tak traci wodę z Z1; razem z agregatem dla wodociągu nie ma już terminu.
    alone = by_id(res.data["dzialania"][1]["wezly"])["apteka-lipowa"]
    assert alone["termin_po"] is not None
    razem = by_id(res.data["razem"]["wezly"])
    assert razem["apteka-lipowa"]["termin_po"] is None
    assert res.data["razem"]["ludzie"] >= res.data["dzialania"][0]["ludzie"]
    assert res.event_ids


def test_action_without_known_deadline_is_reported_not_invented(v2):
    store, teraz = v2
    res = plan_effect(store, plan(paliwo("gosp-brzozowa", 40.0, teraz)), teraz)

    d = res.data["dzialania"][0]
    assert d["wezly"] == [] and d["zasoby"] == []
    assert "brak terminu w danych" in d["opis"]


def test_no_plan_is_a_readable_answer(v2):
    store, teraz = v2
    res = plan_effect(store, None, teraz)

    assert res.data["dzialania"] == [] and "Brak planu" in res.summary
