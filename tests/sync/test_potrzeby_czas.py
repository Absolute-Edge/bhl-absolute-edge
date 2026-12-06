"""#226: potrzeba z karty placówki ma czas pomiaru jak reszta karty, także po eksporcie przez profil."""

import importlib.util
from datetime import datetime
from pathlib import Path

import pytest

from golab.events.store import EventStore
from golab.ingest.excel import ingest_source
from golab.profiles import load_profiles
from golab.sync.bundle import preview_export

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("gen_gmina_v2", REPO / "scripts" / "gen_gmina_v2.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


@pytest.mark.xfail(reason="czeka na card.py (Tomek)", strict=True)
def test_need_carries_measurement_time_of_card(tmp_path):
    node = "apteka-lipowa"
    gen.generate_only(tmp_path, node, datetime.now().replace(second=0, microsecond=0))
    store = EventStore(tmp_path / "apteka.db", node)
    ingest_source(store, tmp_path / f"{node}.xlsx", root=tmp_path)
    events = preview_export(store, load_profiles()[node], "gmina").events
    store.close()
    state = next(e for e in events if e.subject == "stan_placowki")
    need = next(e for e in events if e.subject == "potrzeba")
    assert need.value.get("czas_pomiaru") == state.value["czas_pomiaru"]
