import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from golab.events.store import EventStore
from golab.ingest.excel import ingest_source
from golab.planning.impact import impact_analysis, what_unblocks
from golab.profiles import load_profiles
from golab.schemas import EventType, Source, make_event
from golab.sync.bundle import apply_bundle, preview_export

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("gen_gmina_v2", REPO / "scripts" / "gen_gmina_v2.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)

# „Teraz” z zegara: zdarzenia dostają ts z zegara, a czas z przyszłości jest odrzucany (#76).
NOW = datetime.now(UTC).replace(microsecond=0)
H = timedelta(hours=1)
SRC = Source(file="data/gmina_v2/zaleznosci.xlsx", locator="Zaleznosci!A2:E2")


def edge(store, od, do, bufor=None, rodzaj="prąd"):
    v = {"od": od, "do": do, "rodzaj": rodzaj}
    if bufor is not None:
        v["bufor_h"] = bufor
    return store.new_event(EventType.status, "zaleznosc", v, SRC, "ingest_source")


def reg(store, fid, **fields):
    src = Source(file="data/gmina_v2/placowki.xlsx", locator="Placowki!A2:J2")
    return store.new_event(EventType.status, "placowka_rejestr", {"id": fid, **fields}, src, "ingest_source")


def dl(tmin, tmax=None, zrodla=()):
    return {"termin_min": tmin, "termin_max": tmax, "zrodla": list(zrodla)}


def rows_by_id(rows):
    return {r["id"]: r for r in rows}


def test_chain_with_buffer_and_registry(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    reg(store, "os-rynek", nazwa="Rynek", klasa="B", ludzie=800)
    edge(store, "prad", "SUW-1", 0)
    edge(store, "SUW-1", "Z1", 6, "woda")
    z1 = edge(store, "Z1", "os-rynek", 0, "woda")
    res = impact_analysis(store, NOW, own={"prad": dl(NOW - H, NOW - H)})
    p = rows_by_id(res.data["placowki"])["os-rynek"]
    assert p["termin_min"] == (NOW + 5 * H).isoformat()
    assert p["przyczyna"] == ["prad", "SUW-1", "Z1", "os-rynek"]
    assert p["ludzie"] == 800 and p["klasa"] == "B"
    assert "ev:" + z1.id[:8] in p["zrodla"]
    assert z1.id in res.event_ids
    assert f"os-rynek o {(NOW + 5 * H):%H:%M} przez prad → SUW-1 → Z1 → os-rynek" in res.summary


def test_cycle_terminates_and_keeps_own_time(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    edge(store, "a", "b", 1)
    edge(store, "b", "a", 1, "woda")
    res = impact_analysis(store, NOW, own={"a": dl(NOW)})
    p = rows_by_id(res.data["placowki"])
    assert p["a"]["termin_min"] == NOW.isoformat()
    assert p["b"]["termin_min"] == (NOW + H).isoformat()


def test_two_paths_pick_earlier_and_name_its_cause(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    edge(store, "AGR-DPS", "dps-lesna", 0)
    edge(store, "P3", "Z2", 5, "woda")
    edge(store, "Z2", "dps-lesna", 0, "woda")
    own = {"AGR-DPS": dl(NOW.replace(hour=12, minute=30)), "P3": dl(NOW.replace(hour=10, minute=37))}
    p = rows_by_id(impact_analysis(store, NOW, own=own).data["placowki"])["dps-lesna"]
    assert p["termin_min"] == NOW.replace(hour=12, minute=30).isoformat()
    assert p["przyczyna"] == ["AGR-DPS", "dps-lesna"]


def test_missing_buffer_counts_as_zero_with_warning(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    edge(store, "prad", "SUW-1", None)
    edge(store, "SUW-1", "Z1", 6, "woda")
    res = impact_analysis(store, NOW, own={"prad": dl(NOW)})
    assert rows_by_id(res.data["placowki"])["Z1"]["termin_min"] == (NOW + 6 * H).isoformat()
    assert any("bufor_h" in w for w in res.data["ostrzezenia"])
    assert "Ostrzeżenia:" in res.summary


def test_min_and_max_propagate_separately(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    edge(store, "prad", "SUW-1", 0)
    edge(store, "SUW-1", "Z1", 2, "woda")
    own = {"prad": dl(NOW - 2 * H, NOW + H)}
    p = rows_by_id(impact_analysis(store, NOW, own=own).data["placowki"])["Z1"]
    assert p["termin_min"] == (NOW).isoformat()
    assert p["termin_max"] == (NOW + 3 * H).isoformat()


@pytest.mark.parametrize("prad_h, expected_h", [(-3, None), (1, 1)])
def test_measurement_rule_blocks_propagation_before_measurement(tmp_path, prad_h, expected_h):
    store = EventStore(tmp_path / "g.db", "gmina")
    zapas = store.new_event(
        EventType.status, "zapas",
        {"czas_pomiaru": (NOW - H).isoformat(), "ilosc": 100}, SRC, "ingest_source",
    )
    edge(store, "prad", "SUW-1", 0)
    own = {
        "prad": dl(NOW + prad_h * H),
        "SUW-1": dl(NOW + 4 * H, zrodla=[zapas.id]),
    }
    p = rows_by_id(impact_analysis(store, NOW, own=own).data["placowki"])["SUW-1"]
    if expected_h is None:
        assert p["termin_min"] == (NOW + 4 * H).isoformat()
        assert p["przyczyna"] == ["SUW-1"]
    else:
        assert p["termin_min"] == (NOW + expected_h * H).isoformat()


def test_what_if_node_down_now(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    reg(store, "os-rynek", klasa="B", ludzie=800)
    edge(store, "prad", "SUW-1", 0)
    edge(store, "SUW-1", "Z1", 6, "woda")
    edge(store, "Z1", "os-rynek", 0, "woda")
    res = impact_analysis(store, NOW, own={}, co_jesli=["SUW-1"])
    assert {r["id"] for r in res.data["dotkniete"]} == {"SUW-1", "Z1", "os-rynek"}
    assert res.data["ludzie_dotknieci"] == 800
    assert res.data["co_jesli"] == ["SUW-1"]
    assert "Jeśli SUW-1 padnie teraz" in res.summary


def test_what_if_reports_dependents_even_when_their_own_term_is_earlier(tmp_path):
    """v2: Z1 schodzi już przez SUW-1 bez prądu (własny termin), więc „SUW-1 pada teraz” nic nie przyspiesza.
    Pytanie „co zależy od SUW-1” ma jednak dać osiedle i szkołę z terminem, a nie 0 ludzi."""
    store = EventStore(tmp_path / "g.db", "gmina")
    reg(store, "os-rynek", klasa="B", ludzie=800)
    reg(store, "szkola-2", klasa="C", ludzie=150)
    edge(store, "SUW-1", "Z1", 6, "woda")
    edge(store, "Z1", "os-rynek", 0, "woda")
    edge(store, "Z1", "szkola-2", 0, "woda")
    res = impact_analysis(store, NOW, own={"Z1": dl(NOW + 2 * H, NOW + 3 * H)}, co_jesli=["SUW-1"])
    rows = rows_by_id(res.data["dotkniete"])
    assert set(rows) == {"SUW-1", "Z1", "os-rynek", "szkola-2"}
    assert res.data["ludzie_dotknieci"] == 950
    assert rows["os-rynek"]["termin_po"] == (NOW + 2 * H).isoformat()
    assert rows["os-rynek"]["wczesniej"] is False and rows["SUW-1"]["wczesniej"] is True
    assert f"os-rynek o {(NOW + 2 * H):%H:%M} (bez zmian)" in res.summary


def test_what_unblocks_ranks_actions_by_people(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    reg(store, "os-rynek", klasa="B", ludzie=800)
    reg(store, "dps-lesna", klasa="A", ludzie=50)
    edge(store, "prad", "SUW-1", 0)
    edge(store, "SUW-1", "os-rynek", 0, "woda")
    edge(store, "AGR-DPS", "dps-lesna", 0)
    own = {"prad": dl(NOW - H), "AGR-DPS": dl(NOW - 2 * H)}
    res = what_unblocks(store, NOW, own=own)
    names = [d["dzialanie"] for d in res.data["dzialania"]]
    assert names == ["odblokuj prad", "odblokuj AGR-DPS"]
    prad, dps = res.data["dzialania"]
    assert prad["ludzie"] == 800 and prad["placowki_ab"] == 1
    assert dps["ludzie"] == 50 and dps["placowki_ab"] == 1
    assert "Co odblokowuje najwięcej" in res.summary


def test_foreign_and_future_edges_are_skipped_with_warning(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    edge(store, "prad", "SUW-1", 0)
    store.append(make_event(
        "stacja-x", 1, EventType.status, "zaleznosc", {"od": "prad", "do": "X", "bufor_h": 0},
        SRC, "ingest_source", ts=NOW - H,
    ))
    store.append(make_event(
        "gmina", 500, EventType.status, "zaleznosc", {"od": "SUW-1", "do": "Y", "bufor_h": 0},
        SRC, "ingest_source", ts=NOW + timedelta(days=1),
    ))
    r = reg(store, "SUW-1", klasa="C", ludzie=10)
    full_zrodlo = store.new_event(
        EventType.status, "zapas", {"czas_pomiaru": (NOW - H).isoformat()}, SRC, "ingest_source"
    )
    res = impact_analysis(store, NOW, own={"prad": {
        "termin_min": (NOW - H).isoformat(), "termin_max": None, "zrodla": ["ev:" + full_zrodlo.id],
    }})
    nodes = rows_by_id(res.data["placowki"])
    assert "X" not in nodes and "Y" not in nodes
    assert any("stacja-x" in w for w in res.data["ostrzezenia"])
    assert any("przyszłości" in w for w in res.data["ostrzezenia"])
    assert all(not i.startswith("ev:") for i in res.event_ids)
    assert full_zrodlo.id in res.event_ids and r.id in res.event_ids
    assert len(res.event_ids) == len(set(res.event_ids))


def test_own_none_uses_stock_forecast(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    reg(store, "os-lesne", klasa="B", ludzie=1200)
    edge(store, "wodociag", "os-lesne", 2, "woda")
    value = {"zasob": "Z2", "ilosc": 600.0, "jm": "m3", "zuzycie_na_h": 100.0, "czas_pomiaru": (NOW - H).isoformat()}
    z2 = make_event("wodociag", 1, EventType.status, "zapas", value, SRC, "ingest_source")
    store.append(z2)
    res = impact_analysis(store, NOW)
    rows = rows_by_id(res.data["placowki"])
    # 600 / 100 = 6 h od pomiaru (zakres ±20%: 5–7.5 h), plus 2 h buforu do osiedla.
    assert rows["wodociag"]["termin_min"] == (NOW + 4 * H).isoformat()
    assert rows["os-lesne"]["termin_min"] == (NOW + 6 * H).isoformat()
    assert rows["os-lesne"]["termin_max"] == (NOW + 8.5 * H).isoformat()
    assert rows["os-lesne"]["przyczyna"] == ["wodociag", "os-lesne"]
    assert z2.id in res.event_ids


@pytest.mark.parametrize("bad", [float("nan"), -2, float("inf"), True])
def test_bad_buffer_counts_as_zero_with_warning(tmp_path, bad):
    store = EventStore(tmp_path / "g.db", "gmina")
    edge(store, "prad", "SUW-1", bad)
    res = impact_analysis(store, NOW, own={"prad": dl(NOW + H)})
    assert rows_by_id(res.data["placowki"])["SUW-1"]["termin_min"] == (NOW + H).isoformat()
    assert any("bufor_h" in w for w in res.data["ostrzezenia"])


def test_load_time_does_not_block_propagation(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    # Zapas bez czas_pomiaru: jest tylko czas wczytania, który nie mówi, czy awaria już się odbiła.
    zapas = store.new_event(EventType.status, "zapas", {"ilosc": 100}, SRC, "ingest_source")
    edge(store, "prad", "SUW-1", 0)
    own = {"prad": dl(NOW - 3 * H), "SUW-1": dl(NOW + 4 * H, zrodla=[zapas.id])}
    p = rows_by_id(impact_analysis(store, NOW, own=own).data["placowki"])["SUW-1"]
    assert p["termin_min"] == (NOW - 3 * H).isoformat() and p["przyczyna"] == ["prad", "SUW-1"]


def test_what_if_unknown_node_and_bad_own_only_warn(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    edge(store, "prad", "SUW-1", 0)
    own = {"prad": dl(NOW + H, zrodla=["deadbeef" * 8]), "x": None}
    res = impact_analysis(store, NOW, own=own, co_jesli=["ghost"])
    assert res.data["dotkniete"] == [] and res.data["liczba_dotknietych"] == 0
    assert "ghost" not in rows_by_id(res.data["placowki"])
    assert "deadbeef" * 8 not in res.event_ids
    assert "(własny termin, bez źródła)" in res.summary
    assert len(res.data["ostrzezenia"]) == 3


def test_v2_golden_truth_graph_nodes_get_stock_terms(tmp_path):
    # Liczby gminy v2 (#105): pomiar 07:30, „teraz” 08:15. Terminy dolne przy ±20% zużycia.
    store = EventStore(tmp_path / "g.db", "gmina")
    m = NOW - timedelta(minutes=45)
    for od, do, bufor, rodzaj in [
        ("AGR-ZK", "stacja-orlik", 0, "prad"), ("stacja-orlik", "AGR-P3", 0, "paliwo"), ("stacja-orlik", "AGR-DPS", 0, "paliwo"),
        ("AGR-P3", "P3", 0, "prad"), ("P3", "Z2", 5, "woda"), ("Z2", "os-lesne", 0, "woda"), ("Z2", "dps-lesna", 0, "woda"),
        ("AGR-DPS", "dps-lesna", 0, "prad"), ("SUW-1", "Z1", 6, "woda"), ("Z1", "os-rynek", 0, "woda"),
        ("Z1", "apteka-lipowa", 0, "woda"), ("Z1", "szkola-2", 0, "woda"), ("SIEC", "apteka-lipowa", 4, "chlod"),
    ]:
        edge(store, od, do, bufor, rodzaj)
    for gid, node, litry, zbiornik, spalanie in [("AGR-P3", "wodociag", 30, 120, 8), ("AGR-DPS", "dps-lesna", 18, 60, 3)]:
        store.new_event(EventType.status, "agregat", {
            "id": gid, "obiekt": gid, "node": node, "moc_kw": 10, "paliwo_litry": litry, "pojemnosc_zbiornika_l": zbiornik,
            "spalanie_l_h": spalanie, "krytyczny": True, "mobilny": False, "czas_pomiaru": m.isoformat()}, SRC, "ingest_source")
    for seq, (zasob, ilosc) in enumerate([("Z1", 620), ("Z2", None)], 1):
        store.append(make_event("wodociag", seq, EventType.status, "zapas", {
            "zasob": zasob, "ilosc": ilosc, "jm": "m3", "zuzycie_na_h": {"Z1": 100, "Z2": 60}[zasob], "krytyczny": True,
            "czas_pomiaru": m.isoformat()}, SRC, "ingest_source"))
    rows = rows_by_id(impact_analysis(store, NOW).data["placowki"])
    # AGR-DPS 18 l / 3 l/h, dolna granica 5 h → 12:30; woda przez AGR-P3 (3.1 h → 10:36) → P3 → Z2 (+5 h) dopiero 15:36.
    assert rows["dps-lesna"]["termin_min"] == (m + timedelta(hours=5)).isoformat()
    assert rows["dps-lesna"]["przyczyna"] == ["AGR-DPS", "dps-lesna"]
    assert rows["Z2"]["termin_min"] == (m + timedelta(hours=3.1) + timedelta(hours=5)).isoformat()
    assert rows["Z2"]["przyczyna"] == ["AGR-P3", "P3", "Z2"]
    assert rows["os-lesne"]["termin_min"] == rows["Z2"]["termin_min"]
    assert rows["os-lesne"]["przyczyna"] == ["AGR-P3", "P3", "Z2", "os-lesne"]
    # Z1: 560 m3 / 100 m3/h, dolna granica 4.6 h → 12:06 dla osiedla Rynek i szkoły (apteka ma wcześniejszy własny chłód).
    for f in ("os-rynek", "szkola-2", "apteka-lipowa"):
        assert rows[f]["termin_min"] == (m + timedelta(hours=5.1)).isoformat(), f
        assert rows[f]["przyczyna"] == ["Z1", f]
    # Własny termin placówki też się liczy: chłód apteki (zgłoszone 4.5 h) → 12:00, wcześniej niż woda z Z1.
    store.append(make_event("apteka-lipowa", 1, EventType.status, "zapas", {
        "zasob": "chlod", "autonomia_h": 4.5, "krytyczny": True, "czas_pomiaru": m.isoformat()}, SRC, "ingest_source"))
    rows = rows_by_id(impact_analysis(store, NOW).data["placowki"])
    assert rows["apteka-lipowa"]["termin_min"] == (m + timedelta(hours=4.5)).isoformat()
    assert rows["apteka-lipowa"]["przyczyna"] == ["apteka-lipowa"]
    assert rows["os-rynek"]["termin_min"] == (m + timedelta(hours=5.1)).isoformat()


def test_v2_generator_golden_truth(tmp_path):
    # Godziny z data/gmina_v2/README.md liczone są od „teraz” = 08:15, więc dane generujemy na bieżącym zegarze.
    teraz = datetime.now().replace(second=0, microsecond=0)
    gen.generate(tmp_path, teraz)
    profiles = load_profiles()
    gmina = EventStore(tmp_path / "gmina.db", "gmina")
    try:
        for name in ("placowki", "zaleznosci", "drogi", "agregaty", "meldunki"):
            ingest_source(gmina, tmp_path / gen.BASE / f"{name}.xlsx", root=tmp_path)
        for node in gen.FACILITIES:
            store = EventStore(tmp_path / f"{node}.db", node)
            ingest_source(store, tmp_path / gen.BASE / "placowki" / f"{node}.xlsx", root=tmp_path)
            apply_bundle(gmina, preview_export(store, profiles[node], "gmina"), None, f"{node}.golab")
            store.close()
        res = impact_analysis(gmina)
    finally:
        gmina.close()
    rows = rows_by_id(res.data["placowki"])
    t = teraz.astimezone()

    def przesuniecie(node):
        return datetime.fromisoformat(rows[node]["termin_min"]) - t

    assert przesuniecie("dps-lesna") == timedelta(hours=4, minutes=15)
    assert rows["dps-lesna"]["przyczyna"] == ["AGR-DPS", "dps-lesna"]
    for node in ("os-rynek", "szkola-2"):
        assert przesuniecie(node) == timedelta(hours=3, minutes=51)
        assert rows[node]["przyczyna"] == ["Z1", node]
    assert przesuniecie("os-lesne") == timedelta(hours=7, minutes=21)
    assert rows["os-lesne"]["przyczyna"] == ["AGR-P3", "P3", "Z2", "os-lesne"]
    assert przesuniecie("apteka-lipowa") == timedelta(hours=3, minutes=45)
    assert rows["apteka-lipowa"]["przyczyna"] == ["apteka-lipowa"]
    assert res.data["ostrzezenia"] == []
