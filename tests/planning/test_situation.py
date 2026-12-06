"""#96 situation_overview (kolejka priorytetów) i situation_snapshot (kontrakt §10.2)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from golab.planning.situation import situation_overview, situation_snapshot
from golab.schemas import EventType, Source, make_event
from golab.sync.status import render_status

# „Teraz” z prawdziwego zegara: czas pomiaru z przyszłości jest odrzucany (#76).
NOW = datetime.now(UTC).replace(microsecond=0)
SRC = Source(file="karta.xlsx", locator="A2")
CONTRACT_KEYS = {"teraz", "swiezosc", "kolejka", "placowki", "zaleznosci", "drogi", "sluzby", "niewiedza", "plan", "trasy"}


def add(store, node, subject, value, type="status", measured=NOW - timedelta(hours=1)):
    value = {**value, "czas_pomiaru": measured.isoformat()} if measured else value
    ev = make_event(node, len(store.all(node=node)) + 1, type, subject, value, SRC, "ingest_source")
    store.append(ev)
    return ev


def registry(store, fid, klasa, ludzie, typ="inna", oczekiwany_h=4, nazwa=None):
    value = {"id": fid, "nazwa": nazwa or fid, "typ": typ, "x": 1, "y": 2, "klasa": klasa, "ludzie": ludzie,
             "ludzie_lezacy": 0, "kanal_kontaktu": "patrol"}
    if oczekiwany_h is not None:  # pusta komórka = nie oczekujemy meldunków (odbiorca bez węzła)
        value["oczekiwany_meldunek_h"] = oczekiwany_h
    return add(store, "gmina", "placowka_rejestr", value, measured=None)


def zapas(store, node, zasob, measured=NOW - timedelta(hours=1), **value):
    return add(store, node, "zapas", {"zasob": zasob, "krytyczny": True, **value}, measured=measured)


def station(store, node, connector, measured=NOW - timedelta(minutes=45)):
    value = {"paliwo_on_litry": 8000.0, "dystrybutor_dziala": False, "przylacze_agregatu": connector}
    if connector:
        value["moc_przylacza_kw"] = 15.0
    return add(store, node, "stan_stacji", value, measured=measured)


def depends(store, od, do, rodzaj="paliwo", bufor_h=None):
    return add(store, "gmina", "zaleznosc", {"od": od, "do": do, "rodzaj": rodzaj, "bufor_h": bufor_h}, measured=None)


@pytest.fixture
def lesna(empty_store):
    """Mała gmina Leśna z §2.4: Orlik zablokowany, Z1 się kończy, szpital na paliwie, apteka, DPS milczy, Bór bez przyłącza."""
    s = empty_store
    for fid, klasa, ludzie in [("wodociag", "A", 800), ("szpital-pow", "A", 300), ("p3", "B", 600),
                               ("apteka-lipowa", "B", 300), ("dps-lesna", "A", 60),
                               ("stacja-orlik", "B", 0), ("stacja-bor", "C", 0)]:
        registry(s, fid, klasa, ludzie, typ="stacja_paliw" if fid.startswith("stacja") else "inna")
    zapas(s, "p3", "paliwo", ilosc=120.0, zuzycie_na_h=40.0, jm="l")  # 2.5 h od pomiaru → teraz + 1.5 h
    zapas(s, "wodociag", "Z1", ilosc=440.0, zuzycie_na_h=100.0, jm="m3")  # 3.6 h → teraz + 2.6 h
    zapas(s, "szpital-pow", "ON", ilosc=300.0, zuzycie_na_h=60.0, jm="l")  # 4.1 h → teraz + 3.1 h
    zapas(s, "apteka-lipowa", "chłód", autonomia_h=8.0)  # teraz + 7 h
    zapas(s, "dps-lesna", "paliwo", measured=NOW - timedelta(hours=7), autonomia_h=4.0)  # stare dane
    station(s, "stacja-orlik", connector=True)
    station(s, "stacja-bor", connector=False)
    for target in ("p3", "szpital-pow", "dps-lesna"):
        depends(s, "stacja-orlik", target)
    return s


def queue(store):
    return situation_snapshot(store, NOW)["kolejka"]


def ids(items):
    return [it["node"] for it in items]


def test_queue_follows_golden_order_cause_first(lesna):
    order = ids(queue(lesna))

    assert order == ["stacja-orlik", "wodociag", "szpital-pow", "p3", "apteka-lipowa", "dps-lesna", "stacja-bor"]
    assert [it["poziom"] for it in queue(lesna)] == ["PILNE"] * 4 + ["UWAGA", "BRAK_DANYCH", "NORMALNE"]


def test_cause_inherits_earliest_deadline_of_its_effects(lesna):
    orlik = queue(lesna)[0]

    assert orlik["czynnosc"].startswith("Uruchom dystrybutor")
    assert sorted(orlik["odblokowuje"]) == ["dps-lesna", "p3", "szpital-pow"]
    assert orlik["termin_min"] == (NOW + timedelta(hours=1.5)).isoformat()  # p3, najwcześniejszy skutek
    assert orlik["ludzie"] == 960 and orlik["klasa"] == "A"
    assert orlik["akcja"] == "otworz_plan"


def test_cause_sorts_before_effect_even_on_full_tie(empty_store):
    s = empty_store
    registry(s, "a-skutek", "A", 100)
    registry(s, "z-stacja", "C", 0, typ="stacja_paliw")
    zapas(s, "a-skutek", "paliwo", ilosc=100.0, zuzycie_na_h=50.0)
    station(s, "z-stacja", connector=True)
    depends(s, "z-stacja", "a-skutek")

    assert ids(queue(s)) == ["z-stacja", "a-skutek"]


def test_every_item_has_verb_deadline_effect_source_age_and_action(lesna):
    for it in queue(lesna):
        assert it["czynnosc"] and it["skutek"] and it["akcja"]
        assert it["zrodla"] and all(z.startswith("ev:") for z in it["zrodla"])
        assert isinstance(it["wiek_min"], int)
    szpital = next(it for it in queue(lesna) if it["node"] == "szpital-pow")
    assert szpital["termin_min"] == (NOW + timedelta(hours=3.1)).isoformat()
    assert "300 osób" in szpital["skutek"]


def test_levels_by_slack_after_execution_time(empty_store):
    s = empty_store
    for fid, hours in [("pilne", 3.5), ("uwaga", 8.5), ("spokojnie", 12.0)]:
        registry(s, fid, "B", 10)
        zapas(s, fid, "x", measured=NOW, autonomia_h=hours)

    levels = {it["node"]: it["poziom"] for it in queue(s)}

    # zapas = termin − teraz − 1 h na wykonanie: 2.5 h → PILNE, 7.5 h → UWAGA, 11 h → NORMALNE
    assert levels == {"pilne": "PILNE", "uwaga": "UWAGA", "spokojnie": "NORMALNE"}


def test_ties_broken_by_class_then_people_then_id(empty_store):
    s = empty_store
    for fid, klasa, ludzie in [("b", "B", 900), ("a2", "A", 50), ("a1", "A", 50), ("a3", "A", 70)]:
        registry(s, fid, klasa, ludzie)
        zapas(s, fid, "x", measured=NOW, autonomia_h=2.0)

    assert ids(queue(s)) == ["a3", "a1", "a2", "b"]


def test_stale_facility_is_unknown_with_patrol_action(lesna):
    dps = next(it for it in queue(lesna) if it["node"] == "dps-lesna")

    assert dps["poziom"] == "BRAK_DANYCH" and dps["akcja"] == "wyslij_patrol"
    assert "7" in dps["skutek"]


def test_snapshot_has_contract_keys_and_empty_plan(lesna):
    snap = situation_snapshot(lesna, NOW)

    assert set(snap) == CONTRACT_KEYS
    assert snap["teraz"] == NOW.isoformat()
    assert snap["plan"] is None and snap["trasy"] == []
    json.dumps(snap)  # panel dostaje JSON


def test_empty_store_gives_empty_snapshot(empty_store):
    snap = situation_snapshot(empty_store, NOW)

    assert snap["kolejka"] == [] and snap["placowki"] == [] and snap["swiezosc"] == []
    assert "(pusta)" in render_status(snap)


def test_freshness_ok_stale_never(lesna):
    registry(lesna, "kpp", "B", 0)
    swiezosc = {w["node"]: w for w in situation_snapshot(lesna, NOW)["swiezosc"]}

    assert swiezosc["stacja-orlik"] == {"node": "stacja-orlik", "wiek_min": 45, "stan": "ok"}
    assert swiezosc["dps-lesna"]["stan"] == "stare" and swiezosc["dps-lesna"]["wiek_min"] == 420
    assert swiezosc["kpp"] == {"node": "kpp", "wiek_min": None, "stan": "nigdy"}


def test_facilities_carry_registry_fields_and_earliest_loss(lesna):
    placowki = {p["id"]: p for p in situation_snapshot(lesna, NOW)["placowki"]}

    w = placowki["wodociag"]
    assert (w["klasa"], w["ludzie"], w["x"], w["y"], w["typ"]) == ("A", 800, 1, 2, "inna")
    assert w["najwczesniej_min"] == (NOW + timedelta(hours=2.6)).isoformat()
    assert w["przyczyna"] == ["Z1"] and w["stan"] == "dziala"
    assert placowki["stacja-orlik"]["stan"] == "zablokowana"


def test_dependencies_and_roads_only_from_gmina(lesna):
    add(lesna, "gmina", "droga", {"od": "W3", "do": "W7", "odcinek": "D-12", "czas_min": 12, "stan": "zablokowana"})
    add(lesna, "p3", "droga", {"od": "W1", "do": "W2", "odcinek": "D-1", "czas_min": 5, "stan": "przejezdna"})
    depends(lesna, "SUW-1", "Z1", rodzaj="woda", bufor_h=6)

    snap = situation_snapshot(lesna, NOW)

    assert [d["odcinek"] for d in snap["drogi"]] == ["D-12"]
    zal = {(z["od"], z["do"]): z for z in snap["zaleznosci"]}
    assert zal[("SUW-1", "Z1")]["bufor_h"] == 6 and zal[("SUW-1", "Z1")]["stan"] == "?"
    orlik_p3 = zal[("stacja-orlik", "p3")]
    assert orlik_p3["stan"] == "zablokowana"


def test_roads_take_newer_service_report(lesna):
    """#183: snapshot.drogi to stan po meldunkach (effective_roads), z czasem pomiaru i ev: meldunku."""
    from golab.ingest.meldunki import AUTHOR

    add(lesna, "gmina", "droga", {"od": "W3", "do": "W7", "odcinek": "D-12", "czas_min": 12, "stan": "przejezdna"},
        measured=NOW - timedelta(hours=2))
    report = lesna.new_event(EventType.status, "droga", {
        "jednostka": "KPP", "typ": "droga", "kanal": "radio", "pole": "D-12", "wartosc": "zablokowana",
        "wiarygodnosc": "srednia", "czas_pomiaru": (NOW - timedelta(minutes=25)).isoformat()}, SRC, AUTHOR)

    d12 = situation_snapshot(lesna, NOW)["drogi"][0]

    assert d12["odcinek"] == "D-12" and d12["stan"] == "zablokowana"
    assert d12["czas_pomiaru"] == (NOW - timedelta(minutes=25)).isoformat()
    assert "ev:" + report.id[:8] in d12["zrodla"]


def test_unknowns_come_from_blind_spot_map(lesna):
    niewiedza = situation_snapshot(lesna, NOW)["niewiedza"]

    dps = next(n for n in niewiedza if n["node"] == "dps-lesna")
    assert dps["wiek_h"] == 7.0 and dps["akcja"]


def test_unknowns_keep_class_action_type_and_sources_for_mission_tab(lesna):
    """#183: Misja sortuje po klasie, dzieli patrol/radio i pokazuje ev:, więc migawka nie gubi tych pól."""
    dps = next(n for n in situation_snapshot(lesna, NOW)["niewiedza"] if n["node"] == "dps-lesna")

    assert dps["klasa"] == "A" and dps["nazwa"] == "dps-lesna"
    assert dps["akcja_typ"] == "patrol"
    assert dps["zrodla"] and all(z.startswith("ev:") for z in dps["zrodla"])


def test_overview_summary_speaks_queue_with_citations(lesna):
    result = situation_overview(lesna, NOW)

    assert result.summary.startswith("Kolejka: 1. ▲ Uruchom dystrybutor")
    assert "[ev:" in result.summary
    assert result.data["kolejka"] == queue(lesna)
    assert result.event_ids


def test_mvp_station_without_edges_unlocks_all_critical_generators(store):
    from golab.planning.stock import stock_rows

    generators = [r for r in stock_rows(store, NOW)[0] if r["rodzaj"] == "agregat"]
    kolejka = queue(store)

    orlik = kolejka[0]
    assert orlik["node"] == "stacja-orlik" and orlik["przyczyna"] is True
    assert sorted(orlik["odblokowuje"]) == ["AGR-DPS", "AGR-P3", "AGR-SZTAB"]
    assert orlik["termin_min"] == min(generators, key=lambda r: r["termin_min"])["termin_min"]
    assert "gmina" in ids(kolejka)  # agregat sztabu to też placówka


def test_edge_to_generator_id_resolves_to_its_facility(store):
    depends(store, "stacja-orlik", "AGR-DPS")

    kolejka = queue(store)
    orlik = next(it for it in kolejka if it["node"] == "stacja-orlik")
    dps = next(it for it in kolejka if it["node"] == "dps-lesna")

    assert orlik["odblokowuje"] == ["AGR-DPS"]
    assert orlik["termin_min"] == dps["termin_min"]
    # Przyczyna stoi przed swoim skutkiem, ale nie przed cudzymi, wcześniejszymi terminami (wodociąg, AGR-P3).
    assert ids(kolejka).index("stacja-orlik") == ids(kolejka).index("dps-lesna") - 1
    assert ids(kolejka)[0] == "wodociag"


def test_deadline_propagates_through_dependency_graph(empty_store):
    """#95: odbiorca bez własnego zapasu traci funkcję po buforze od upadku źródła (termin z impact_analysis)."""
    s = empty_store
    registry(s, "zrodlo", "B", 10)
    registry(s, "odbiorca", "A", 500)
    zapas(s, "zrodlo", "woda", measured=NOW, autonomia_h=2.0)
    zapas(s, "odbiorca", "woda", measured=NOW, autonomia_h=10.0)
    depends(s, "zrodlo", "odbiorca", rodzaj="woda", bufor_h=1)

    odbiorca = next(it for it in queue(s) if it["node"] == "odbiorca")
    placowka = next(p for p in situation_snapshot(s, NOW)["placowki"] if p["id"] == "odbiorca")

    assert odbiorca["termin_min"] == (NOW + timedelta(hours=3)).isoformat()  # 2 h źródła + 1 h bufora, nie 10 h
    assert placowka["przyczyna"] == ["zrodlo", "odbiorca"]
    assert "zrodlo → odbiorca" in odbiorca["skutek"]


def test_station_without_own_edges_does_not_claim_all_generators_when_graph_exists(store):
    depends(store, "stacja-orlik", "AGR-DPS")
    store.append(make_event("stacja-bor", 1, "status", "stan_stacji",
                            {"paliwo_on_litry": 3000.0, "dystrybutor_dziala": False, "przylacze_agregatu": False,
                             "czas_pomiaru": (NOW - timedelta(hours=1)).isoformat()}, SRC, "ingest_source"))

    bor = next(it for it in queue(store) if it["node"] == "stacja-bor")

    assert bor["odblokowuje"] == [] and bor["poziom"] == "NORMALNE"
    assert bor["czynnosc"].startswith("Sprowadź elektryka")


def test_never_reported_facility_with_known_deadline_stays_in_queue(store):
    """Placówka nie wysłała pakietu, ale gmina zna termin jej agregatu: to skutek z terminem, nie „?”."""
    registry(store, "dps-lesna", "A", 38, oczekiwany_h=2)

    dps = next(it for it in queue(store) if it["node"] == "dps-lesna")

    assert dps["poziom"] != "BRAK_DANYCH" and dps["termin_min"]


def test_snapshot_takes_operational_plan_and_routes_when_available(empty_store, monkeypatch):
    """#104: plan z golab.logistics.plan.load_operational_plan; trasy snapshotu to trasy planu."""
    import sys
    import types

    plan = {"id": "PLAN-abc", "status": "proposed", "przydzialy": [], "niezaspokojone": [], "ostrzezenia": [],
            "trasy": [{"pojazd": "OSP-1", "przystanki": []}], "warunkowy": False}
    fake = types.ModuleType("golab.logistics.plan")
    fake.load_operational_plan = lambda store, plan_id=None: plan
    monkeypatch.setitem(sys.modules, "golab.logistics.plan", fake)

    snap = situation_snapshot(empty_store, NOW)

    assert snap["plan"]["id"] == "PLAN-abc" and "trasy" not in snap["plan"]
    assert snap["trasy"] == [{"pojazd": "OSP-1", "przystanki": []}]


def test_snapshot_without_plan_module_or_plan_keeps_empty_keys(empty_store, monkeypatch):
    import sys
    import types

    fake = types.ModuleType("golab.logistics.plan")
    fake.load_operational_plan = lambda store, plan_id=None: None
    monkeypatch.setitem(sys.modules, "golab.logistics.plan", fake)

    snap = situation_snapshot(empty_store, NOW)

    assert snap["plan"] is None and snap["trasy"] == []


@pytest.fixture
def water(empty_store):
    """POMPA → Z (bufor 6 h) → osiedle (800 os., bez własnych danych) i apteka (własny chłód 2 h)."""
    s = empty_store
    registry(s, "wodociag", "B", 0)
    registry(s, "osiedle", "B", 800, oczekiwany_h=None)
    registry(s, "apteka", "A", 60)
    zapas(s, "wodociag", "Z", measured=NOW, autonomia_h=4.0)
    zapas(s, "apteka", "chlod", measured=NOW, autonomia_h=2.0)
    for od, do, bufor in [("POMPA", "Z", 6), ("Z", "osiedle", 0), ("Z", "apteka", 0)]:
        depends(s, od, do, rodzaj="woda", bufor_h=bufor)
    return s


def test_graph_cause_groups_receivers_and_counts_all_descendants(water):
    kolejka = queue(water)
    z = next(it for it in kolejka if it["node"] == "Z")

    assert z["przyczyna"] is True and z["czynnosc"].startswith("Uruchom POMPA")
    assert sorted(z["odblokowuje"]) == ["apteka", "osiedle"]
    assert z["ludzie"] == 860 and z["klasa"] == "A"  # apteka też zależy od Z, choć jej termin jest własny
    assert z["termin_min"] == (NOW + timedelta(hours=4)).isoformat()
    assert "osiedle" not in ids(kolejka)  # odbiorca bez własnych danych nie ma własnej akcji


def test_receiver_behind_blocked_station_folds_into_station_cause(store):
    registry(store, "os-lesne", "B", 1200, oczekiwany_h=None)
    for od, do, bufor in [("stacja-orlik", "AGR-P3", 0), ("AGR-P3", "P3", 0), ("P3", "os-lesne", 5)]:
        rodzaj = "paliwo" if od == "stacja-orlik" else "woda"
        depends(store, od, do, rodzaj=rodzaj, bufor_h=bufor)

    kolejka = queue(store)
    orlik = next(it for it in kolejka if it["node"] == "stacja-orlik")

    assert "os-lesne" not in ids(kolejka)
    assert "os-lesne" in orlik["odblokowuje"] and orlik["ludzie"] >= 1200
