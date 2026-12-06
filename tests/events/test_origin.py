"""#190: pochodzenie zdarzenia (origin_of) i lista sprzętu z właścicielem (equipment) na danych gmina v2."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from golab.events.origin import equipment, origin_of
from golab.events.store import EventStore
from golab.schemas import Source

_spec = importlib.util.spec_from_file_location("v2_store", Path(__file__).resolve().parents[1] / "planning" / "v2_store.py")
_v2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_v2)


@pytest.fixture(scope="module")
def v2(tmp_path_factory):
    store, teraz = _v2.build_v2(tmp_path_factory.mktemp("v2"))
    yield store, teraz
    store.close()


def one(store, **kw):
    def ok(e):
        return all(e.value.get(k) == v if k not in ("subject", "node") else getattr(e, k) == v for k, v in kw.items())
    found = [e for e in store.all() if ok(e)]
    assert found, kw
    return found[0]


def item(items, id_):
    found = [i for i in items if i["id"] == id_]
    assert len(found) == 1, (id_, [i["id"] for i in items])
    return found[0]


KEYS = {"kategoria", "kto", "jak", "podpisany", "przyniosl", "plik", "wiarygodnosc"}


def test_package_event_origin(v2):
    store, _ = v2
    ev = one(store, subject="pojazd", id="BECZ-1")
    o = origin_of(store, ev)
    assert set(o) >= KEYS
    assert o["kategoria"] == "placowka"
    assert o["kto"] == "gosp-brzozowa"
    assert o["jak"] == "pakiet"
    assert o["podpisany"] is False
    assert o["przyniosl"] == "gosp-brzozowa"
    assert o["plik"] == "gosp-brzozowa.golab"
    assert o["wiarygodnosc"] == "srednia"  # pakiet bez podpisu


def test_report_origin_is_service_by_radio(v2):
    store, _ = v2
    ev = one(store, subject="zasoby_sluzby", jednostka="osp-lesna", pole="agregat_kw")
    o = origin_of(store, ev)
    assert (o["kategoria"], o["kto"], o["jak"], o["wiarygodnosc"]) == ("sluzba", "osp-lesna", "radio", "srednia")
    assert o["przyniosl"] == "dowódca zmiany"
    assert o["plik"] == "meldunki.xlsx"


def test_registry_origin_is_gmina(v2):
    store, _ = v2
    o = origin_of(store, one(store, subject="agregat", id="AGR-ZK"))
    assert (o["kategoria"], o["kto"], o["jak"], o["wiarygodnosc"]) == ("gmina", "gmina", "rejestr", "wysoka")
    assert o["plik"] == "agregaty.xlsx"
    assert o["przyniosl"] is None


def test_hospital_report_is_service_without_registry(v2):
    store, _ = v2
    o = origin_of(store, one(store, subject="stan_szpitala", pole="prad_sieciowy"))
    assert o["kategoria"] == "sluzba"  # szpital-pow: typ szpital w rejestrze placówek


def test_signed_package_is_high(tmp_path):
    store = EventStore(tmp_path / "g.db", "gmina")
    src = Source(file="x.xlsx", locator="A1")
    ev = EventStore(tmp_path / "a.db", "apteka").new_event("status", "zapas", {"zasob": "chlod"}, src, "ingest_source")
    store.append(ev)
    store.new_event("status", "import_pakietu", {"od": "apteka", "plik": "apteka.golab", "podpisany": True,
                                                  "utworzony": ev.ts.isoformat()}, Source(file="apteka.golab", locator="p"),
                    "golab-sync")
    o = origin_of(store, store.get(ev.id))
    assert (o["jak"], o["podpisany"], o["wiarygodnosc"], o["przyniosl"]) == ("pakiet", True, "wysoka", "apteka")


def test_equipment_owners(v2):
    store, teraz = v2
    res = equipment(store, teraz)
    items = res.data["sprzet"]
    zk = item(items, "AGR-ZK")
    assert (zk["co"], zk["moc_kw"], zk["kategoria"], zk["skad"]["jak"]) == ("agregat", 30.0, "gmina", "rejestr")
    becz = item(items, "BECZ-1")
    assert (becz["kategoria"], becz["wlasciciel"], becz["ladownosc"], becz["jm"]) == ("placowka", "gosp-brzozowa", 5000.0, "l")
    assert becz["skad"]["jak"] == "pakiet"
    osp = item(items, "AGR-OSP")  # rejestr agregatów i meldunek OSP to jeden agregat
    assert (osp["moc_kw"], osp["kategoria"], osp["skad"]["jak"], osp["skad"]["wiarygodnosc"]) == (12.0, "sluzba", "radio", "srednia")
    assert len(osp["zrodla"]) >= 2
    assert not [i for i in items if i["wlasciciel"] == "osp-lesna" and i["co"] == "agregat" and i["id"] != "AGR-OSP"]


def test_equipment_covers_offers_transport_and_patrols(v2):
    store, teraz = v2
    items = equipment(store, teraz).data["sprzet"]
    offer = [i for i in items if i["wlasciciel"] == "budowlana-polna" and i["co"] == "agregat"]
    assert offer and offer[0]["moc_kw"] == 30.0 and offer[0]["skad"]["jak"] == "pakiet"
    transport = [i for i in items if i["wlasciciel"] == "osp-lesna" and i["co"] == "transport"]
    assert transport and transport[0]["ladownosc"] == 1000.0
    patrol = [i for i in items if i["co"] == "patrol"]
    assert patrol and patrol[0]["wlasciciel"] == "kpp" and patrol[0]["dostepny_od"] and patrol[0]["dostepny_do"]


def test_equipment_cites_every_item(v2):
    store, teraz = v2
    res = equipment(store, teraz)
    full = set(res.event_ids)
    for i in res.data["sprzet"]:
        assert i["zrodla"], i["id"]
        for z in i["zrodla"]:
            assert z.startswith("ev:") and any(f.startswith(z[3:]) for f in full)
        assert set(i) >= {"id", "co", "jm", "wlasciciel", "kategoria", "dostepny_od", "dostepny_do",
                          "zajety_w_planie", "gdzie", "skad", "zrodla"}


def test_equipment_marks_plan(v2, tmp_path):
    store, teraz = v2
    from golab.logistics.plan import load_operational_plan, propose_operational_plan

    if load_operational_plan(store) is None:
        propose_operational_plan(store, teraz)
    plan = load_operational_plan(store)
    items = equipment(store, teraz).data["sprzet"]
    busy = {i["id"]: i["zajety_w_planie"] for i in items if i["zajety_w_planie"]}
    assert busy.get("BECZ-1") == plan["id"]
    assert all(v == plan["id"] for v in busy.values())
