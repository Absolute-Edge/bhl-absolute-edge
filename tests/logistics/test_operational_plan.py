"""Plan operacyjny (#104): kolejka + dopasowanie + trasy w jednym planie, id jak w planie paliwowym, decyzja operatora."""

from datetime import datetime, timedelta

import pytest

from golab.events.store import EventStore
from golab.ingest.meldunki import AUTHOR
from golab.logistics.plan import (
    approve_operational_plan,
    describe_operational_plan,
    load_operational_plan,
    patrol_preview,
    propose_operational_plan,
    reject_operational_plan,
)
from golab.planning.situation import situation_overview
from golab.schemas import Source, make_event

NOW = datetime.now().astimezone().replace(microsecond=0)
MEASURED = NOW - timedelta(hours=1)
ROADS = [
    ("gmina", "budowlana-polna", "D-3", 5),
    ("gmina", "W1", "D-1", 4),
    ("W1", "wodociag", "D-6", 8),
    ("W1", "apteka-lipowa", "D-4", 3),
    ("gmina", "osp-lesna", "D-17", 2),
    ("gmina", "stacja-orlik", "D-2", 6),
    ("gmina", "kpp", "D-18", 3),
    ("wodociag", "dps-lesna", "D-9", 6),
    ("W1", "gosp-brzozowa", "D-10", 15),
]


def add(store, node, type, subject, value, author="ingest_source"):
    ev = make_event(node, len(store.all(node=node)) + 1, type, subject, value, Source(file=f"{node}.xlsx", locator="A2"), author)
    store.append(ev)
    return ev


def road(store, od, do, odcinek, czas):
    return add(store, "gmina", "status", "droga", {"od": od, "do": do, "odcinek": odcinek, "czas_min": czas, "stan": "przejezdna",
                                                   "czas_pomiaru": MEASURED.isoformat()})


def need(store, node, hours, **value):
    return add(store, node, "need", "potrzeba", {"kategoria": "agregat", "ilosc": 1, "jm": "szt",
                                                 "termin": (NOW + timedelta(hours=hours)).isoformat(), **value})


def offer(store, node, **value):
    return add(store, node, "offer", "oferta", {"zasob": "agregat", "ilosc_oferowana": 1, "jm": "szt", **value})


def generator(store, gid, node, moc_kw, krytyczny=False):
    return add(store, "gmina", "status", "agregat", {"id": gid, "obiekt": node, "node": node, "moc_kw": moc_kw, "paliwo_litry": 60.0,
                                                     "pojemnosc_zbiornika_l": 100.0, "spalanie_l_h": 7.0, "krytyczny": krytyczny,
                                                     "mobilny": True, "czas_pomiaru": MEASURED.isoformat()})


def registry(store, fid, kanal="radio", oczekiwany_h=4):
    return add(store, "gmina", "status", "placowka_rejestr", {"id": fid, "nazwa": fid, "typ": "inna", "x": 1, "y": 1, "klasa": "A",
                                                              "ludzie": 100, "ludzie_lezacy": 0, "oczekiwany_meldunek_h": oczekiwany_h,
                                                              "kanal_kontaktu": kanal})


@pytest.fixture
def store(tmp_path):
    s = EventStore(tmp_path / "gmina.db", node="gmina")
    for row in ROADS:
        road(s, *row)
    yield s
    s.close()


def plans(store):
    return store.all(type="plan", subject="plan_operacyjny")


def test_suw1_end_to_end_rejects_weak_generator_and_cites_offer(store):
    need_ev = need(store, "wodociag", 4, moc_kw_min=25)
    offer(store, "budowlana-polna", moc_kw=30, dostepne_do=(NOW + timedelta(hours=8)).isoformat())
    generator(store, "AGR-OSP", "osp-lesna", 12)

    r = propose_operational_plan(store, NOW)
    plan = r.data["plan"]

    assert len(plan["przydzialy"]) == 1
    p = plan["przydzialy"][0]
    assert (p["od"], p["do"], p["zasob"]) == ("budowlana-polna", "wodociag", "agregat")
    assert any("12 kW < 25 kW" in o["powod"] for o in plan["odrzucone"])
    hm = (NOW + timedelta(hours=8)).strftime("%H:%M")
    assert any(hm in w and "budowlana-polna" in w for w in plan["ostrzezenia"])
    assert plan["id"].startswith("PLAN-")
    assert plan["status"] == "proposed"
    assert len(plans(store)) == 1
    assert "[ev:" + need_ev.id[:8] + "]" in r.summary
    assert "12 kW < 25 kW" in r.summary


def test_queue_order_puts_critical_station_first(store):
    registry(store, "wodociag", oczekiwany_h=4)
    add(store, "wodociag", "status", "zapas", {"zasob": "Z1", "ilosc": 200.0, "zuzycie_na_h": 100.0, "jm": "m3", "krytyczny": True,
                                              "czas_pomiaru": MEASURED.isoformat()})
    need(store, "apteka-lipowa", 2, moc_kw_min=1)
    need(store, "wodociag", 3, moc_kw_min=25)
    offer(store, "budowlana-polna", moc_kw=30)
    assert situation_overview(store, NOW).data["kolejka"][0]["node"] == "wodociag"

    plan = propose_operational_plan(store, NOW).data["plan"]

    assert [p["do"] for p in plan["przydzialy"]] == ["wodociag"]
    assert any(u["node"] == "apteka-lipowa" for u in plan["niezaspokojone"])


def test_same_content_gives_same_id_on_recompute(store):
    need(store, "wodociag", 4, moc_kw_min=25)
    offer(store, "budowlana-polna", moc_kw=30)

    first = propose_operational_plan(store, NOW).data["plan"]
    later = propose_operational_plan(store, NOW + timedelta(minutes=5)).data["plan"]

    assert first["id"] == later["id"]
    assert first["status"] == later["status"] == "proposed"


def test_approve_then_propose_returns_approved_without_new_event(store):
    need(store, "wodociag", 4, moc_kw_min=25)
    offer(store, "budowlana-polna", moc_kw=30)
    pid = propose_operational_plan(store, NOW).data["plan"]["id"]

    approve_operational_plan(store, pid, "wójt")

    assert load_operational_plan(store, pid)["status"] == "approved"
    assert load_operational_plan(store)["status"] == "approved"
    before = len(plans(store))
    again = propose_operational_plan(store, NOW).data["plan"]
    assert (again["id"], again["status"]) == (pid, "approved")
    assert len(plans(store)) == before
    with pytest.raises(ValueError, match="approved"):
        approve_operational_plan(store, pid, "wójt")


def test_reject_recompute_approve_cycle(store):
    need(store, "wodociag", 4, moc_kw_min=25)
    offer(store, "budowlana-polna", moc_kw=30)
    rejected_id = propose_operational_plan(store, NOW).data["plan"]["id"]
    reject_operational_plan(store, rejected_id, "wójt", "najpierw sprawdzić drogę")

    again = propose_operational_plan(store, NOW).data["plan"]
    assert again["id"] != rejected_id
    assert again["status"] == "proposed"
    approve_operational_plan(store, again["id"], "wójt")

    old = load_operational_plan(store, rejected_id)
    assert old["status"] == "rejected"
    assert old["powod"] == "najpierw sprawdzić drogę"


def test_no_plan_and_unknown_id(store):
    assert load_operational_plan(store) is None
    assert load_operational_plan(store, "PLAN-000000000000") is None
    with pytest.raises(ValueError, match="nieznany plan"):
        approve_operational_plan(store, "PLAN-000000000000", "wójt")


def test_reserved_station_generator_is_not_used(store):
    add(store, "stacja-orlik", "status", "stan_stacji", {"paliwo_on_litry": 8000.0, "dystrybutor_dziala": False,
                                                        "przylacze_agregatu": True, "moc_przylacza_kw": 20.0,
                                                        "czas_pomiaru": MEASURED.isoformat()})
    generator(store, "AGR-ZK", "gmina", 30)
    need(store, "wodociag", 4, moc_kw_min=25)

    plan = propose_operational_plan(store, NOW).data["plan"]

    assert plan["przydzialy"] == []
    assert any(u["node"] == "wodociag" for u in plan["niezaspokojone"])
    assert any("AGR-ZK zarezerwowany dla stacja-orlik" in w for w in plan["ostrzezenia"])


def test_fuel_vehicle_carries_load_and_route_visits_both_stops(store):
    need(store, "dps-lesna", 6, kategoria="ON", ilosc=40, jm="l")
    offer(store, "budowlana-polna", zasob="ON", ilosc_oferowana=80, jm="l")
    add(store, "gosp-brzozowa", "resource", "pojazd", {"id": "BECZ-1", "rodzaj": "beczkowoz", "ladownosc": 5000, "jm": "l",
                                                       "baza": "gosp-brzozowa"})

    plan = propose_operational_plan(store, NOW).data["plan"]

    assert plan["przydzialy"][0]["pojazd"] == "BECZ-1"
    [trasa] = [t for t in plan["trasy"] if t["pojazd"] == "BECZ-1"]
    assert [s["node"] for s in trasa["przystanki"]] == ["budowlana-polna", "dps-lesna"]
    # Przyjazd z karty trasy (pojazd rusza z bazy), nie dojazd wprost z miejsca oferty.
    assert plan["przydzialy"][0]["przyjazd"] == trasa["przystanki"][1]["przyjazd"]


def test_two_loads_from_one_place_share_one_pickup_stop(store):
    need(store, "dps-lesna", 6, kategoria="ON", ilosc=40, jm="l")
    need(store, "gosp-brzozowa", 8, kategoria="ON", ilosc=30, jm="l")
    offer(store, "budowlana-polna", zasob="ON", ilosc_oferowana=80, jm="l")
    add(store, "gosp-brzozowa", "resource", "pojazd", {"id": "BECZ-1", "rodzaj": "beczkowoz", "ladownosc": 5000, "jm": "l",
                                                       "baza": "gosp-brzozowa"})

    plan = propose_operational_plan(store, NOW).data["plan"]

    [trasa] = plan["trasy"]
    nodes = [s["node"] for s in trasa["przystanki"]]
    assert nodes.count("budowlana-polna") == 1
    assert sorted(nodes) == ["budowlana-polna", "dps-lesna", "gosp-brzozowa"]
    assert trasa["przystanki"][0]["co"] == "pobierz 40 l ON; pobierz 30 l ON"


def test_vehicle_too_small_gives_warning_and_no_pojazd(store):
    need(store, "dps-lesna", 6, kategoria="ON", ilosc=40, jm="l")
    offer(store, "budowlana-polna", zasob="ON", ilosc_oferowana=80, jm="l")
    add(store, "gosp-brzozowa", "resource", "pojazd", {"id": "BECZ-1", "rodzaj": "beczkowoz", "ladownosc": 10, "jm": "l",
                                                       "baza": "gosp-brzozowa"})

    plan = propose_operational_plan(store, NOW).data["plan"]

    assert "pojazd" not in plan["przydzialy"][0]
    assert any(w.startswith("brak pojazdu dla 40 l ON") for w in plan["ostrzezenia"])


def _stale_station(store):
    registry(store, "dps-lesna", kanal="patrol", oczekiwany_h=4)
    add(store, "dps-lesna", "status", "stan_placowki", {"czas_pomiaru": (NOW - timedelta(hours=7)).isoformat()})


def _kurier(store):
    for pole, w in (("dostepny", True), ("wyjazd", NOW.isoformat()), ("powrot", (NOW + timedelta(hours=3)).isoformat())):
        add(store, "gmina", "resource", "kurier", {"jednostka": "kpp", "typ": "kurier", "pole": pole, "wiarygodnosc": "srednia",
                                                   "kanal": "radio", "wartosc": w, "czas_pomiaru": MEASURED.isoformat()},
            author=AUTHOR)


def test_patrol_route_visits_stale_facility_when_kurier_reports(store):
    _stale_station(store)
    _kurier(store)

    plan = propose_operational_plan(store, NOW).data["plan"]

    [trasa] = [t for t in plan["trasy"] if t["pojazd"] == "patrol kpp"]
    assert "dps-lesna" in [s["node"] for s in trasa["przystanki"]]


def test_no_patrol_without_kurier_reports(store):
    _stale_station(store)

    plan = propose_operational_plan(store, NOW).data["plan"]

    assert not [t for t in plan["trasy"] if t["pojazd"].startswith("patrol")]


def test_patrol_preview_visits_stale_facility(store):
    _stale_station(store)
    _kurier(store)

    r = patrol_preview(store, NOW)

    [card] = [t for t in r.data["trasy"] if t["pojazd"] == "patrol kpp"]
    assert "dps-lesna" in [s["node"] for s in card["przystanki"]]
    assert "patrol kpp: " in r.summary
    assert "dps-lesna [ev:" in r.summary


def test_patrol_preview_without_kurier_has_no_routes(store):
    _stale_station(store)

    r = patrol_preview(store, NOW)

    assert r.data["trasy"] == []
    assert r.summary == "brak dostępnego patrolu"


def test_patrol_preview_writes_no_event(store):
    _stale_station(store)
    _kurier(store)
    before = len(store.all())

    patrol_preview(store, NOW)

    assert len(store.all()) == before


def test_route_card_has_directed_segments(store):
    _stale_station(store)
    _kurier(store)

    [card] = patrol_preview(store, NOW).data["trasy"]

    [stop] = card["przystanki"]
    assert stop["node"] == "dps-lesna"
    assert stop["odcinki"] == [
        {"odcinek": "D-18", "od": "kpp", "do": "gmina"},
        {"odcinek": "D-1", "od": "gmina", "do": "W1"},
        {"odcinek": "D-6", "od": "W1", "do": "wodociag"},
        {"odcinek": "D-9", "od": "wodociag", "do": "dps-lesna"},
    ]
    assert stop["przez"] == ["D-18", "D-1", "D-6", "D-9"]
    assert [(o["od"], o["do"]) for o in card["powrot"]["odcinki"]] == [
        ("dps-lesna", "wodociag"), ("wodociag", "W1"), ("W1", "gmina"), ("gmina", "kpp")]


def test_describe_has_sections_and_cited_przydzial(store):
    need(store, "wodociag", 4, moc_kw_min=25)
    offer(store, "budowlana-polna", moc_kw=30, dostepne_do=(NOW + timedelta(hours=8)).isoformat())
    generator(store, "AGR-OSP", "osp-lesna", 12)
    plan = propose_operational_plan(store, NOW).data["plan"]

    text = describe_operational_plan(plan)

    assert "Plan operacyjny PLAN-" in text
    assert "Przydziały:" in text
    assert "Odrzuceni kandydaci:" in text
    przydzial = next(line for line in text.splitlines() if "budowlana-polna → wodociag" in line)
    assert "[ev:" in przydzial


def test_queue_item_on_graph_node_ranks_the_owning_facility(store):
    from golab.logistics.plan import _needs

    add(store, "wodociag", "status", "zapas", {"zasob": "Z1", "ilosc": 200.0, "jm": "m3", "czas_pomiaru": MEASURED.isoformat()})
    need(store, "apteka-lipowa", 2, moc_kw_min=1)
    need(store, "wodociag", 3, moc_kw_min=25)
    # Kolejka v2: „Uruchom SUW-1 (zasila Z1)” ma węzeł Z1, a „Zabezpiecz paliwo AGR-P3” węzeł wodociag dalej.
    kolejka = [{"node": "Z1"}, {"node": "apteka-lipowa"}, {"node": "wodociag"}]
    assert [n["node"] for n in _needs(store, kolejka)] == ["wodociag", "apteka-lipowa"]
