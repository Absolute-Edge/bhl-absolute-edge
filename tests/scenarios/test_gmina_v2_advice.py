"""#144: porady z kodu na danych v2. Pełna gmina (złota prawda z README §2.4) i sama apteka (test na 2 laptopy)."""

from __future__ import annotations

import pytest

from golab.planning.advice import advise
from test_gmina_v2 import lesna  # noqa: F401 (fixture)
from test_gmina_v2_partial import apteka_only  # noqa: F401 (fixture)


@pytest.fixture(scope="module")
def full(lesna):  # noqa: F811
    return advise(lesna["gmina"])


def by(result, rodzaj, node):
    return next(p for p in result.data["porady"] if p["rodzaj"] == rodzaj and p["node"] == node)


def test_station_first_with_municipal_generator(full):
    first = full.data["porady"][0]

    assert first["node"] == "stacja-orlik" and "agregat AGR-ZK (30 kW)" in first["co"]
    assert "AGR-P3" in first["dlaczego"] and "nie zatankujesz" in first["jesli_nic"]


def test_pump_gets_company_generator_and_reasons(full):
    suw = by(full, "przyczyna", "Z1")

    assert suw["co"].startswith("Uruchom SUW-1") and "agregat budowlana-polna (30 kW)" in suw["co"]
    assert "AGR-OSP osp-lesna 12 kW < 25 kW" in suw["dlaczego"]
    assert any("dostępny do" in r for r in suw["ryzyko"])


def test_pharmacy_gets_osp_generator_and_insulin_fallback_to_dps(full):
    apteka = by(full, "skutek", "apteka-lipowa")
    move = by(full, "przeniesienie", "apteka-lipowa")
    porady = full.data["porady"]

    assert "agregat AGR-OSP (12 kW)" in apteka["co"]
    assert porady.index(move) == porady.index(apteka) + 1
    assert "do DPS w Nowinach" in move["co"] and "insulina (140 op.)" in move["co"]
    assert "wariant zapasowy" in move["dlaczego"] and "AGR-DPS" in move["dlaczego"]


def test_unknowns_and_blocked_station(full):
    assert "kurs patrolu" in by(full, "brak_danych", "dps-lesna")["co"]
    assert "radio" in by(full, "brak_danych", "wodociag")["co"]  # Z2 „?”
    assert "elektryka lub agregat z rozdzielnią" in by(full, "blokada", "stacja-bor")["co"]


def test_every_advice_has_sources_and_no_duplicates(full):
    porady = full.data["porady"]
    keys = [(p["rodzaj"], p["node"]) for p in porady]

    assert all(p["zrodla"] for p in porady) and len(keys) == len(set(keys))
    assert "gosp-brzozowa" in [p["node"] for p in porady if p["rodzaj"] == "przydzial"]


def test_only_pharmacy_still_gives_honest_advice(apteka_only):  # noqa: F811
    result = advise(apteka_only)
    porady = result.data["porady"]
    move = by(result, "przeniesienie", "apteka-lipowa")

    assert porady[0]["node"] == "wodociag" and porady[0]["co"].startswith("Dowieź paliwo do AGR-P3")
    assert "agregat AGR-ZK (30 kW)" in by(result, "skutek", "apteka-lipowa")["co"]  # bez stacji ZK jest wolny
    assert "wariant zapasowy" in move["dlaczego"] and any("nigdy nie meldował" in r for r in move["ryzyko"])
    assert "nigdy nie meldował" in by(result, "brak_danych", "dps-lesna")["dlaczego"]


def test_dps_with_fresh_need_but_old_reading_is_stale_in_snapshot(lesna):  # noqa: F811
    from golab.planning.situation import situation_snapshot

    dps = next(w for w in situation_snapshot(lesna["gmina"])["swiezosc"] if w["node"] == "dps-lesna")

    assert dps["stan"] == "stare" and dps["wiek_min"] >= 420  # #162: potrzeba z pakietu nie odmładza danych


@pytest.fixture
def approved(lesna, tmp_path):  # noqa: F811
    """Kopia gminy v2 z zatwierdzonym planem operacyjnym (#104), żeby nie zmieniać wspólnej bazy modułu."""
    from golab.events.store import EventStore
    from golab.logistics.plan import approve_operational_plan, propose_operational_plan

    lesna["gmina"].backup_to(tmp_path / "gmina.db")
    store = EventStore(tmp_path / "gmina.db", "gmina")
    approve_operational_plan(store, propose_operational_plan(store).data["plan"]["id"], "test")
    yield store
    store.close()


def test_approved_plan_sets_truck_arrival_and_covers_every_assignment(approved):
    porady = advise(approved).data["porady"]
    dps = by(advise(approved), "brak_danych", "dps-lesna")

    assert "40 l ON z budowlana-polna" in dps["co"] and "(BECZ-1)" in dps["co"]  # #166: godzina z karty trasy
    assert not [r for p in porady for r in p["ryzyko"] if "poza zatwierdzonym" in r]  # OSP i rezerwacja AGR-ZK też
