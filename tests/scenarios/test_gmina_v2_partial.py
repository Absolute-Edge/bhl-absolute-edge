"""#141: test na 2 laptopy (#139) zaczyna się od jednej placówki. Do gminy dotarła tylko apteka.

Gmina ma swój rejestr, zależności, drogi, agregaty i meldunki, a z placówek tylko pakiet apteki. Kolejka ma być
uczciwa: „?” tylko tam, gdzie czekamy na meldunek, ludzie liczeni z grafu, nazwy z rejestru, bez „120.0 osób”.
"""

from __future__ import annotations

import re
from datetime import datetime

import pytest

from golab.events.store import EventStore
from golab.ingest.excel import ingest_source
from golab.planning.situation import situation_overview, situation_snapshot
from golab.profiles import load_profiles
from golab.sync.bundle import apply_bundle, preview_export
from test_gmina_v2 import GMINA_FILES, gen


@pytest.fixture(scope="module")
def apteka_only(tmp_path_factory):
    out = tmp_path_factory.mktemp("apteka")
    gen.generate(out, datetime.now().replace(second=0, microsecond=0))
    gmina = EventStore(out / "gmina.db", "gmina")
    for name in GMINA_FILES:
        ingest_source(gmina, out / gen.BASE / f"{name}.xlsx", root=out)
    apteka = EventStore(out / "apteka.db", "apteka-lipowa")
    ingest_source(apteka, out / gen.BASE / "placowki" / "apteka-lipowa.xlsx", root=out)
    apply_bundle(gmina, preview_export(apteka, load_profiles()["apteka-lipowa"], "gmina"), None, "apteka.golab")
    apteka.close()
    yield gmina
    gmina.close()


def test_freshness_lists_only_facilities_we_expect_reports_from(apteka_only):
    stany = {w["node"]: w["stan"] for w in situation_snapshot(apteka_only)["swiezosc"]}

    assert stany["apteka-lipowa"] == "ok" and stany["dps-lesna"] == "nigdy"
    assert not {"os-lesne", "os-rynek", "szkola-2", "szpital-pow"} & set(stany)


def test_water_utility_counts_people_who_depend_on_its_generator(apteka_only):
    kolejka = situation_snapshot(apteka_only)["kolejka"]
    wod = next(it for it in kolejka if it["node"] == "wodociag")

    assert "AGR-P3" not in [it["node"] for it in kolejka]  # jedna pozycja dla agregatu wodociągu, nie dwie
    assert wod["ludzie"] >= 786 and wod["klasa"] == "A"  # osiedle Leśne i DPS za P3 → Z2
    assert wod["czynnosc"].startswith("Dowieź paliwo do AGR-P3 dla Wodociągi MPGK Chełm")
    assert "Orlen Strupin Mały" in wod["czynnosc"] and "Horodyszcze" in wod["skutek"]


def test_queue_text_is_for_people(apteka_only):
    summary = situation_overview(apteka_only).summary
    texts = " ".join(it["czynnosc"] + " " + it["skutek"] for it in situation_snapshot(apteka_only)["kolejka"])

    assert ".0 osób" not in texts and "dotyczy 0 osób" not in texts
    assert "chlod" not in texts and "chłód" in texts
    assert "Uruchom stacja-orlik" not in texts
    assert not re.search(r"(\d\d:\d\d)–\1", summary)  # zakres bez rozrzutu to jedna godzina


def test_pharmacy_age_is_from_its_reading_not_from_import(apteka_only):
    apteka = next(w for w in situation_snapshot(apteka_only)["swiezosc"] if w["node"] == "apteka-lipowa")

    assert apteka["stan"] == "ok" and 44 <= apteka["wiek_min"] <= 50  # odczyty sprzed 45 min (#162)
