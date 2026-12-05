"""#16: cały scenariusz „paliwo jest, prądu nie ma” na funkcjach, bez LLM i bez ACP.

ingest stacji → eksport z białą listą → pakiet .golab → import w gminie (dwa razy) → ingest agregatów
→ zablokowany zasób → plan → zatwierdzenie → 3 tankowania → ewidencja.

Asercje to złota prawda z #3/#19. Każdy etap pomija się sam (importorskip), dopóki kod jego
właściciela nie trafi na main, więc test można uruchamiać od razu i rośnie razem z projektem.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import load_workbook

from golab.events.store import EventStore
from golab.profiles import load_profile
from golab.sync.bundle import import_bundle, preview_export, write_bundle

REPO = Path(__file__).resolve().parents[2]
STANY = "data/stacja_orlik/stany.xlsx"
AGREGATY = "data/gmina/agregaty.xlsx"
PROFILE = "config/profiles/stacja_paliw.yaml"

EXPORTED_FIELDS = {
    "paliwo_on_litry", "paliwo_pb_litry", "dystrybutor_dziala",
    "terminal_platniczy_dziala", "przylacze_agregatu", "moc_przylacza_kw",
}
GOLDEN_QUEUE = [("AGR-P3", 3.75, 90.0), ("AGR-SZTAB", 5.0, 60.0), ("AGR-DPS", 6.0, 42.0)]


def _secrets() -> list[str]:
    """Wartości, które nie mogą pojawić się w gminie: cena, obroty i cały arkusz Klienci."""
    wb = load_workbook(REPO / STANY, read_only=True)
    stany = {r[0]: r[1] for r in list(wb["Stany"].iter_rows(values_only=True))[1:]}
    klienci = list(wb["Klienci"].iter_rows(values_only=True))[1:]
    # Krótkie liczby (rabaty, limity) mogą przypadkiem wystąpić w hashu zdarzenia, a hashe zawierają
    # znaczniki czasu, więc taki test byłby niestabilny. Sprawdzamy nazwy kluczy, firmy i 10-cyfrowe NIP-y.
    keys = ['"cena_on"', '"obroty_dzien"', '"firma"', '"nip"', '"rabat_gr_l"', '"limit_l_mies"']
    values = [str(stany["cena_on"]), str(stany["obroty_dzien"])]
    return keys + values + [str(v) for firma, nip, *_ in klienci for v in (firma, nip)]


@pytest.fixture
def nodes(tmp_path, monkeypatch):
    # Źródła zdarzeń mają być ścieżkami względem repo ("data/..."), tak jak w demo.
    monkeypatch.chdir(REPO)
    stacja = EventStore(tmp_path / "stacja.db", "stacja-orlik")
    gmina = EventStore(tmp_path / "gmina.db", "gmina")
    yield stacja, gmina, tmp_path
    stacja.close()
    gmina.close()


def _station_to_gmina(stacja, gmina, tmp_path):
    excel = pytest.importorskip("golab.ingest.excel", reason="czeka na #10 (ingest Excela)")
    excel.ingest_source(stacja, STANY)
    bundle = preview_export(stacja, load_profile(PROFILE), "gmina")
    path = write_bundle(bundle, tmp_path / "outbox")
    first = import_bundle(gmina, path)
    second = import_bundle(gmina, path)  # patrol przyniósł ten sam pendrive drugi raz
    excel.ingest_source(gmina, AGREGATY)
    return bundle, path, first, second


def _approved_plan(stacja, gmina, tmp_path):
    plan_mod = pytest.importorskip("golab.planning.plan", reason="czeka na #12 (plan paliwowy)")
    _station_to_gmina(stacja, gmina, tmp_path)
    plan = plan_mod.propose_fuel_plan(gmina, hours=2.0)
    plan_mod.approve_plan(gmina, plan.id, operator="operator-gminy")
    return plan_mod, plan


def test_station_bundle_reaches_gmina_without_secrets(nodes):
    stacja, gmina, tmp_path = nodes
    bundle, path, first, second = _station_to_gmina(stacja, gmina, tmp_path)

    # Do pakietu trafia tylko stan stacji, z 6 polami z białej listy.
    assert [e.subject for e in bundle.events] == ["stan_stacji"]
    fields = set(bundle.events[0].value) - {"_pochodzi_z"}
    assert fields == EXPORTED_FIELDS

    # Drugi import tego samego pliku niczego nie dubluje.
    assert (first.added, first.duplicates) == (1, 0)
    assert (second.added, second.duplicates) == (0, 1)
    assert len(gmina.all(subject="stan_stacji")) == 1

    # Pakiet mieści się w budżecie z #9 (< 2 KB).
    assert path.stat().st_size < 2048

    # Zero wycieków: ani w pakiecie, ani w całej bazie gminy.
    gmina_dump = "\n".join(e.model_dump_json() for e in gmina.all())
    leaks = [s for s in _secrets() if s in gmina_dump or s in bundle.model_dump_json()]
    assert leaks == []


def test_every_event_in_gmina_has_a_source(nodes):
    stacja, gmina, tmp_path = nodes
    _station_to_gmina(stacja, gmina, tmp_path)
    for e in gmina.all():
        assert e.source.file and e.source.locator, f"zdarzenie {e.id[:8]} ({e.subject}) bez źródła"


def test_gmina_detects_blocked_fuel(nodes):
    fuel = pytest.importorskip("golab.planning.fuel", reason="czeka na #11 (blokada i prognoza)")
    stacja, gmina, tmp_path = nodes
    _station_to_gmina(stacja, gmina, tmp_path)

    blocked = fuel.find_blocked_resources(gmina)
    assert len(blocked) == 1
    b = blocked[0]
    assert b.node == "stacja-orlik"
    assert b.fuel == {"on": 8000.0, "pb": 5000.0}
    assert b.przylacze_agregatu is True and b.moc_przylacza_kw == 20.0

    forecast = [(g.id, h) for g, h in fuel.critical_forecast(gmina)[0]]
    assert forecast == [(gid, h) for gid, h, _ in GOLDEN_QUEUE]


def test_fuel_plan_matches_golden_truth_and_gets_approved(nodes):
    stacja, gmina, tmp_path = nodes
    plan_mod, plan = _approved_plan(stacja, gmina, tmp_path)

    assert plan.power is not None
    assert (plan.power.generator_id, plan.power.to_node, plan.power.hours, plan.power.fuel_needed_l) == (
        "AGR-ZK", "stacja-orlik", 2.0, 14.0,
    )
    assert [(s.generator_id, s.hours_left, s.liters) for s in plan.queue] == GOLDEN_QUEUE
    assert [s.order for s in plan.queue] == [1, 2, 3]
    assert sum(s.liters for s in plan.queue) == 192.0
    assert plan.warnings == []

    # Plan wskazuje zdarzenia, z których powstał, a one istnieją w bazie gminy.
    assert plan.source_event_ids and all(gmina.get(eid) for eid in plan.source_event_ids)

    approved, _ = plan_mod.load_plan(gmina, plan.id)
    assert approved.status == "approved"


def test_plan_is_reproducible(nodes):
    plan_mod = pytest.importorskip("golab.planning.plan", reason="czeka na #12 (plan paliwowy)")
    stacja, gmina, tmp_path = nodes
    _station_to_gmina(stacja, gmina, tmp_path)
    assert plan_mod.propose_fuel_plan(gmina).id == plan_mod.propose_fuel_plan(gmina).id


def test_three_fuelings_land_in_ledger(nodes):
    ledger = pytest.importorskip("golab.events.ledger", reason="czeka na #13 (ewidencja tankowań)")
    stacja, gmina, tmp_path = nodes
    _, plan = _approved_plan(stacja, gmina, tmp_path)

    for slot in plan.queue:
        ledger.record_delivery(gmina, plan.id, slot.generator_id, slot.liters, operator="operator-gminy", kierowca="kierowca-zk")

    deliveries = gmina.all(type="delivery", subject="tankowanie")
    assert [(e.value["generator_id"], e.value["liters"]) for e in deliveries] == [
        (gid, liters) for gid, _, liters in GOLDEN_QUEUE
    ]
    assert all(e.value["plan_id"] == plan.id and e.value["operator"] == "operator-gminy" for e in deliveries)

    report = ledger.fuel_ledger(gmina)
    assert "192" in report.summary
    assert {e.id for e in deliveries} <= set(report.event_ids)


def test_fueling_without_approved_plan_is_rejected(nodes):
    ledger = pytest.importorskip("golab.events.ledger", reason="czeka na #13 (ewidencja tankowań)")
    plan_mod = pytest.importorskip("golab.planning.plan", reason="czeka na #12 (plan paliwowy)")
    stacja, gmina, tmp_path = nodes
    _station_to_gmina(stacja, gmina, tmp_path)
    plan = plan_mod.propose_fuel_plan(gmina)  # tylko proposed, bez zgody operatora

    with pytest.raises(Exception):
        ledger.record_delivery(gmina, plan.id, "AGR-P3", 90.0, operator="operator-gminy")
    assert gmina.all(type="delivery", subject="tankowanie") == []
