"""scripts/demo_przekazania.py (#178): przekazania między placówkami z zatwierdzonego planu v2 dla dashboardu."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from golab.events.store import EventStore
from golab.events.wydania import in_field, issue_ledger
from golab.logistics.plan import load_operational_plan
from test_gmina_v2 import lesna  # noqa: F401 (fixture)

_spec = importlib.util.spec_from_file_location(
    "demo_przekazania", Path(__file__).resolve().parents[2] / "scripts" / "demo_przekazania.py"
)
demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo)


@pytest.fixture
def seeded(lesna, tmp_path):  # noqa: F811
    lesna["gmina"].backup_to(tmp_path / "gmina.db")
    store = EventStore(tmp_path / "gmina.db", "gmina")
    yield store, demo.seed(store, lesna["teraz"])
    store.close()


def test_plan_approved_and_every_assignment_dispatched(seeded):
    store, out = seeded
    plan = load_operational_plan(store)
    assert plan["id"] == out["plan"] and plan["status"] == "approved"
    wydania = issue_ledger(store).data["wydania"]
    wyjazdy = [w for w in wydania if w["typ"] == "wyjazd"]
    assert len(wyjazdy) == len(plan["przydzialy"]) >= 2
    assert all(w["od"] and w["od"] != w["do"] and w["zlecil"] == demo.OPERATOR and w["event_id"] for w in wydania)


def test_last_transfer_is_still_on_the_road(seeded):
    store, out = seeded
    wydania = issue_ledger(store).data["wydania"]
    assert sum(w["typ"] == "dostawa" for w in wydania) == out["dostarczone"]
    assert len(in_field(store)) == out["w_drodze"] == 1
