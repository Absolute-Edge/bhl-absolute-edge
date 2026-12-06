"""#105: dane gminy Leśna v2 zgodne ze skryptem i ze złotą prawdą z data/gmina_v2/README.md.

Pełna droga jak w demo: każda placówka wczytuje swoją kartę, wysyła pakiet (biała lista profilu), gmina wczytuje
rejestr, zależności, drogi, agregaty i meldunki. Godziny liczymy względem „teraz” (08:15 w scenariuszu): testy
generują dane na prawdziwym zegarze, bo czas pomiaru z przyszłości jest odrzucany (#76).
"""

from __future__ import annotations

import heapq
import importlib.util
import json
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from golab.events.store import EventStore
from golab.events.blind_spots import find_blind_spots
from golab.ingest.excel import ingest_source
from golab.ingest.meldunki import merge_reports
from golab.planning.fuel import find_blocked_resources
from golab.planning.stock import stock_rows
from golab.profiles import load_profiles
from golab.sync.bundle import apply_bundle, preview_export

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("gen_gmina_v2", REPO / "scripts" / "gen_gmina_v2.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)

GMINA_FILES = ("placowki", "zaleznosci", "drogi", "agregaty", "meldunki", "sluzby")
# Przynęty z kart: żadna z nich nie może wyjść z placówki.
PRIVATE = ("cena_on", "obroty_dzien", "cena_m3", "opiekunowie", "sprzedaz", "Zofia", "ARiMR", "uzasadnienie",
           "rezerwa_wlasna", "Przykładowy Transport", "rabat")


def minutes(hhmm: str) -> int:
    """Godzina scenariusza jako minuty od „teraz” (08:15)."""
    h, m = map(int, hhmm.split(":"))
    return (h - 8) * 60 + m - 15


@pytest.fixture(scope="module")
def lesna(tmp_path_factory):
    out = tmp_path_factory.mktemp("lesna")
    teraz = datetime.now().replace(second=0, microsecond=0)
    gen.generate(out, teraz)
    profiles = load_profiles()
    gmina = EventStore(out / "gmina.db", "gmina")
    reports = {name: ingest_source(gmina, out / gen.BASE / f"{name}.xlsx", root=out) for name in GMINA_FILES}
    bundles = {}
    for node in gen.FACILITIES:
        store = EventStore(out / f"{node}.db", node)
        reports[node] = ingest_source(store, out / gen.BASE / "placowki" / f"{node}.xlsx", root=out)
        bundles[node] = preview_export(store, profiles[node], "gmina")
        apply_bundle(gmina, bundles[node], None, f"{node}.golab")
        store.close()
    yield {"gmina": gmina, "teraz": teraz.astimezone(), "reports": reports, "bundles": bundles}
    gmina.close()


def _content(path: Path) -> dict[str, bytes]:
    """Rozpakowana treść XLSX, jak w test_dane_scenariusza.py: nagłówki zip (system, wersja zlib) różnią się
    między Windowsem a Linuksem/macOS, a treść arkuszy nie."""
    with zipfile.ZipFile(path) as z:
        return {name: z.read(name) for name in z.namelist()}


def test_files_in_repo_match_generator(tmp_path):
    written = gen.generate(tmp_path)

    assert len(written) == len(GMINA_FILES) + len(gen.FACILITIES)
    for path in written:
        rel = path.relative_to(tmp_path)
        assert _content(REPO / rel) == _content(path), (
            f"{rel} nie odpowiada skryptowi: uruchom uv run python scripts/gen_gmina_v2.py"
        )


def test_every_file_imports_without_warnings(lesna):
    for name, result in lesna["reports"].items():
        assert result.event_ids, name
        assert result.data["warnings"] == [], (name, result.data["warnings"])


def test_eight_facility_bundles_carry_no_private_values(lesna):
    assert len(lesna["bundles"]) == 8
    for node, bundle in lesna["bundles"].items():
        assert bundle.events, node
        text = bundle.model_dump_json()
        leaked = [p for p in PRIVATE if p in text]
        assert not leaked, (node, leaked)


def test_offer_leaves_facility_without_own_reserve(lesna):
    offers = {(e.node, e.value["zasob"]): e.value for e in lesna["gmina"].all(subject="oferta")}

    assert offers[("sklep-rynek", "woda_butelkowana")]["ilosc_oferowana"] == 4500  # 6000 − 1500 rezerwy
    agregat = offers[("budowlana-polna", "agregat")]
    assert agregat["moc_kw"] == 30
    expected = lesna["teraz"] + timedelta(minutes=minutes("16:00"))
    assert datetime.fromisoformat(agregat["dostepne_do"]) == expected


def test_forecast_matches_golden_truth(lesna):
    rows = {(r["node"], r["zasob"]): r for r in stock_rows(lesna["gmina"], lesna["teraz"])[0]}

    def window(key):
        r = rows[key]
        return tuple(round((datetime.fromisoformat(r[k]) - lesna["teraz"]).total_seconds() / 60)
                     for k in ("termin_min", "termin_max"))

    # Złota prawda (README): godzina scenariusza najwcześniej – najpóźniej, przy spalaniu ±20%.
    assert window(("wodociag", "paliwo AGR-P3")) == (minutes("10:36"), minutes("12:12"))
    assert window(("gmina", "paliwo AGR-SZTAB")) == (minutes("11:36"), minutes("13:48"))
    assert window(("szpital-pow", "paliwo AGR-SZP-POW")) == (minutes("11:54"), minutes("14:12"))
    assert window(("apteka-lipowa", "chlod")) == (minutes("12:00"), minutes("12:00"))
    assert window(("dps-lesna", "paliwo AGR-DPS")) == (minutes("12:30"), minutes("15:00"))
    assert window(("wodociag", "Z1")) == (minutes("12:06"), minutes("14:30"))
    assert rows[("wodociag", "Z2")]["termin_min"] is None  # poziom Z2 nieznany: „?”, nigdy 0


def test_blocked_stations_orlik_with_connector_bor_without(lesna):
    blocked = {b.node: b for b in find_blocked_resources(lesna["gmina"])}

    assert blocked["stacja-orlik"].przylacze_agregatu and blocked["stacja-orlik"].moc_przylacza_kw == 20
    assert not blocked["stacja-bor"].przylacze_agregatu
    assert blocked["stacja-bor"].fuel["on"] == 12000


def test_dps_is_a_blind_spot_after_seven_hours(lesna):
    spots = find_blind_spots(lesna["gmina"], lesna["teraz"]).data["niewiedza"]

    dps = [s for s in spots if s["node"] == "dps-lesna" and s["rodzaj"] == "stare"]
    assert dps and dps[0]["wiek_h"] == 7.0 and dps[0]["akcja_typ"] == "patrol"
    assert any(s["node"] == "wodociag" and s["pole"] == "ilosc" for s in spots)  # Z2 ?
    # Odbiorcy bez węzła i szpital (meldunki radiem) nie są oczekiwani; chłód apteki ma zgłoszoną autonomię.
    assert {s["node"] for s in spots} == {"dps-lesna", "wodociag"}


def _shortest(edges, start, goal):
    graph: dict[str, list[tuple[str, float]]] = {}
    for e in edges:
        graph.setdefault(e["od"], []).append((e["do"], e["czas_min"]))
        graph.setdefault(e["do"], []).append((e["od"], e["czas_min"]))
    best, heap = {start: 0.0}, [(0.0, start)]
    while heap:
        d, u = heapq.heappop(heap)
        if u == goal:
            return d
        for v, w in graph.get(u, []):
            if d + w < best.get(v, float("inf")):
                best[v] = d + w
                heapq.heappush(heap, (d + w, v))
    return None


def test_roads_reach_every_facility_and_d12_forces_detour(lesna):
    roads = [e.value for e in lesna["gmina"].all(subject="droga") if e.author != "ingest_meldunki"]
    open_roads = [r for r in roads if r["stan"] != "zablokowana"]
    registry = [e.value["id"] for e in lesna["gmina"].all(subject="placowka_rejestr")]

    assert [r["odcinek"] for r in roads if r["stan"] == "zablokowana"] == ["D-12"]
    for fid in registry:
        assert _shortest(open_roads, "gmina", fid) is not None, fid
    assert _shortest(roads, "gmina", "szpital-pow") == 23  # gdyby D-12 była przejezdna
    assert _shortest(open_roads, "gmina", "szpital-pow") == 48  # objazd D-7: +25 min


def test_service_reports_merge_channels(lesna):
    facts = {(f["jednostka"], f["pole"]): f for f in merge_reports(lesna["gmina"]).data["fakty"]}

    fuel = facts[("szpital-pow", "paliwo_l")]
    assert fuel["status"] == "sprzeczne" and fuel["wartosc"] == 530  # wariant pesymistyczny, oba cytowane
    d12 = next(f for (_, pole), f in facts.items() if pole == "D-12")
    assert d12["status"] == "potwierdzone 2 kanałami" and d12["wartosc"] == "zablokowana"


def test_snapshot_of_v2_is_json(lesna):
    from golab.planning.situation import situation_snapshot

    snap = situation_snapshot(lesna["gmina"], lesna["teraz"])

    assert {p["id"] for p in snap["placowki"]} >= set(gen.FACILITIES) | {"szpital-pow"}
    json.dumps(snap)


def test_queue_matches_golden_truth(lesna):
    """§2.4: Orlik → SUW-1 → szpital → apteka → … → ? DPS → ● Bór (README, „Kolejka po 30 sekundach”)."""
    from golab.planning.situation import situation_snapshot

    kolejka = situation_snapshot(lesna["gmina"], lesna["teraz"])["kolejka"]
    order = [(it["poziom"], it["node"]) for it in kolejka]

    assert order == [("PILNE", "stacja-orlik"), ("PILNE", "Z1"), ("PILNE", "szpital-pow"), ("PILNE", "apteka-lipowa"),
                     ("PILNE", "gmina"), ("PILNE", "wodociag"), ("BRAK_DANYCH", "dps-lesna"), ("NORMALNE", "stacja-bor")]
    orlik, z1 = kolejka[0], kolejka[1]
    assert {"AGR-P3", "AGR-SZTAB", "AGR-DPS", "AGR-SZP-POW", "os-lesne"} <= set(orlik["odblokowuje"])
    assert orlik["termin_min"] == (lesna["teraz"] + timedelta(minutes=minutes("10:36"))).isoformat()
    assert z1["czynnosc"].startswith("Uruchom SUW-1") and z1["ludzie"] == 1450
    assert sorted(z1["odblokowuje"]) == ["apteka-lipowa", "os-rynek", "szkola-2"]


def test_plan_approval_and_issues(lesna):
    """#108: plan → zatwierdzenie → wydania (README „Dopasowanie i trasy”). Ostatni test modułu: zapisuje plan
    i wydania do wspólnej bazy gminy."""
    from golab.events.wydania import in_field, issue_ledger, record_dispatch, record_handover
    from golab.logistics.plan import approve_operational_plan, load_operational_plan, propose_operational_plan

    gmina = lesna["gmina"]
    plan = propose_operational_plan(gmina, lesna["teraz"]).data["plan"]
    got = {(p["zasob"], p["od"], p["do"]): p for p in plan["przydzialy"]}

    assert got[("agregat", "budowlana-polna", "wodociag")]["moc_kw"] == 30  # SUW-1 ≥ 25 kW
    assert got[("agregat", "osp-lesna", "apteka-lipowa")]["moc_kw"] == 12
    assert got[("ON", "budowlana-polna", "dps-lesna")]["pojazd"] == "BECZ-1"
    assert {"potrzeba": "wodociag ≥ 25 kW", "powod": "agregat osp-lesna 12 kW < 25 kW"} in plan["odrzucone"]
    assert any(w.startswith("AGR-ZK zarezerwowany dla stacja-orlik") for w in plan["ostrzezenia"])
    assert all(p["zrodla"] for p in plan["przydzialy"])
    with pytest.raises(ValueError, match="zatwierdzonego planu"):
        record_dispatch(gmina, plan["id"], "ON", "dps-lesna", 40, "wojt", pojazd="BECZ-1")

    approve_operational_plan(gmina, plan["id"], "wojt")
    assert load_operational_plan(gmina)["status"] == "approved"
    assert propose_operational_plan(gmina, lesna["teraz"]).data["plan"]["id"] == plan["id"]  # bez nowej wersji

    out = record_dispatch(gmina, plan["id"], "ON", "dps-lesna", 40, "wojt", pojazd="BECZ-1")
    assert out.value["od"] == "budowlana-polna" and out.value["jm"] == "l"
    assert [(f["zasob"], f["do"], f["ilosc"]) for f in in_field(gmina)] == [("ON", "dps-lesna", 40.0)]
    record_handover(gmina, plan["id"], "ON", "dps-lesna", 40, "wojt", pojazd="BECZ-1")
    assert in_field(gmina) == []
    ledger = issue_ledger(gmina).data["wydania"]
    assert [(w["typ"], w["zlecil"], w["plan"]) for w in ledger] == [("wyjazd", "wojt", plan["id"]),
                                                                   ("dostawa", "wojt", plan["id"])]
