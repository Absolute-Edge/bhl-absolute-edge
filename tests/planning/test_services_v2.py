"""#188: rejestr służb i meldunki SAR i WOT z data/gmina_v2 w migawce (snapshot.sluzby)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from golab.planning.situation import situation_snapshot

_spec = importlib.util.spec_from_file_location("v2_store", Path(__file__).resolve().parent / "v2_store.py")
_v2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_v2)


@pytest.fixture(scope="module")
def sluzby(tmp_path_factory):
    store, teraz = _v2.build_v2(tmp_path_factory.mktemp("v2"))
    yield {r["id"]: r for r in situation_snapshot(store, teraz)["sluzby"]}
    store.close()


def test_registry_has_six_services_with_kind(sluzby):
    kinds = {sid: r["rodzaj"] for sid, r in sluzby.items()}
    assert kinds == {"kpp": "policja", "psp": "psp", "osp-lesna": "osp", "sar": "sar", "wot": "wojsko",
                     "szpital-pow": "szpital"}
    assert all(r["baza"] and r["kanal_kontaktu"] and r["zrodla"] for r in sluzby.values())


def test_sar_and_wot_report_resources(sluzby):
    assert sluzby["sar"]["zasoby"] == {"pojazdy_dostepne": 1}
    assert sluzby["wot"]["zasoby"] == {"pojazdy_dostepne": 2, "transport_paliwa_l": 2000, "agregat_kw": 20}
    assert sluzby["wot"]["kanaly"] == ["telefon"]
    assert sluzby["psp"]["ostatni_meldunek"] is None  # w rejestrze, bez meldunku
