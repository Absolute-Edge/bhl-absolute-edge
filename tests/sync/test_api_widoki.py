"""Adresy GET dla zakładek dashboardu: ewidencja, czarna skrzynka, pakiety, placówka, dziennik (tylko odczyt)."""

from __future__ import annotations

from pathlib import Path

from golab.audit.blackbox import BlackBox
from golab.events.store import EventStore
from golab.ingest.excel import ingest_source
from test_api import OCTET, _bundle, _port, _req, _station_db, start  # noqa: F401 (start to fixture)

AGREGATY = Path(__file__).resolve().parents[2] / "data/gmina_v2/agregaty.xlsx"


def test_ewidencja_empty_ledger_has_both_parts(start):
    status, _, data = _req(_port(start()), "GET", "/api/ewidencja")

    assert status == 200
    assert data["wydania"] == {"wydania": [], "pozycje": [], "w_terenie": [], "ostrzezenia": []}
    assert data["paliwo"]["tankowania"] == [] and data["paliwo"]["razem_wydane_l"] == 0.0


def test_skrzynka_returns_newest_first_and_respects_n(tmp_path, start):
    srv = start()
    box = BlackBox(srv.db, "gmina")
    box.prompt("s1", "Ile paliwa ma stacja?")
    box.permission_decision("s1", "Plan tankowania", "allow", "Piotr")
    box.close()

    status, _, data = _req(_port(srv), "GET", "/api/skrzynka?n=1")
    assert status == 200
    assert [(e["kind"], e["payload"]["operator"]) for e in data["entries"]] == [("permission_decision", "Piotr")]
    assert len(_req(_port(srv), "GET", "/api/skrzynka")[2]["entries"]) == 2


def test_skrzynka_rejects_bad_n(start):
    port = _port(start())
    for bad in ("0", "501", "abc", "-1"):
        status, _, data = _req(port, "GET", f"/api/skrzynka?n={bad}")
        assert status == 400 and "1–500" in data["blad"]


def test_pakiety_lists_imports_newest_first(tmp_path, start):
    port = _port(start())
    assert _req(port, "GET", "/api/pakiety")[2] == {"importy": []}

    raw = _bundle(tmp_path).read_bytes()
    _req(port, "POST", "/api/import?plik=pierwszy.golab", raw, OCTET)
    _req(port, "POST", "/api/import?plik=drugi.golab", raw, OCTET)

    importy = _req(port, "GET", "/api/pakiety")[2]["importy"]
    assert [(i["plik"], i["dodane"], i["duplikaty"]) for i in importy] == [("drugi.golab", 0, 1), ("pierwszy.golab", 1, 0)]
    assert all(i["od"] == "stacja-orlik" and i["podpisany"] is False and i["event_id"] for i in importy)


def test_placowka_shows_what_leaves_and_what_stays(tmp_path, start):
    srv = start(node="stacja-orlik", db=_station_db(tmp_path))

    status, _, data = _req(_port(srv), "GET", "/api/placowka?do=gmina")

    assert status == 200 and data["node"] == "stacja-orlik" and data["do"] == "gmina"
    (row,) = data["zdarzenia"]
    assert row["wychodzi"] == {"paliwo_on_litry": 8000, "dystrybutor_dziala": False}
    assert sorted(row["zostaje"]) == ["cena_on", "obroty_dzien"]
    assert row["plik"] == "data/stacja_orlik/stany.xlsx" and row["miejsce"] == "Stany!A2:C9"


def test_placowka_on_gmina_node_is_400(start):
    status, _, data = _req(_port(start()), "GET", "/api/placowka")
    assert status == 400 and "gmina" in data["blad"]


def test_zdarzenia_newest_first_with_filters(tmp_path, start):
    port = _port(start())
    assert _req(port, "GET", "/api/zdarzenia")[2] == {"razem": 0, "zdarzenia": []}

    raw = _bundle(tmp_path).read_bytes()
    _req(port, "POST", "/api/import?plik=p.golab", raw, OCTET)

    data = _req(port, "GET", "/api/zdarzenia")[2]
    assert data["razem"] == len(data["zdarzenia"]) == 2
    first, second = data["zdarzenia"]
    assert (first["ts"], first["seq"]) >= (second["ts"], second["seq"])
    assert {e["node"] for e in data["zdarzenia"]} == {"gmina", "stacja-orlik"}
    assert all("sig" not in e and e["podpisany"] is False and e["source"]["file"] for e in data["zdarzenia"])

    only = _req(port, "GET", "/api/zdarzenia?wezel=stacja-orlik&n=1")[2]
    assert only["razem"] == 1 and only["zdarzenia"][0]["node"] == "stacja-orlik"
    assert _req(port, "GET", "/api/zdarzenia?typ=plan")[2] == {"razem": 0, "zdarzenia": []}


def test_zdarzenia_rejects_bad_type_and_n(start):
    port = _port(start())
    status, _, data = _req(port, "GET", "/api/zdarzenia?typ=cokolwiek")
    assert status == 400 and "status" in data["blad"]
    for bad in ("0", "1001", "x"):
        assert _req(port, "GET", f"/api/zdarzenia?n={bad}")[0] == 400


def test_unknown_get_is_still_404(start):
    assert _req(_port(start()), "GET", "/api/nie-ma")[0] == 404


def test_sprzet_empty_then_generators_with_origin(start):
    srv = start()
    status, _, data = _req(_port(srv), "GET", "/api/sprzet")
    assert status == 200
    assert data["sprzet"] == [] and data["teraz"] and data["podsumowanie"]

    store = EventStore(srv.db, "gmina")
    try:
        ingest_source(store, str(AGREGATY))
    finally:
        store.close()

    data = _req(_port(srv), "GET", "/api/sprzet")[2]
    assert data["sprzet"] and data["podsumowanie"]
    for row in data["sprzet"]:
        assert row["skad"]["kategoria"] in {"placowka", "sluzba", "gmina"}
        assert row["skad"]["jak"] == "rejestr"
        assert row["zrodla"] and all(z.startswith("ev:") for z in row["zrodla"])
    assert any(r["id"] in {"AGR-ZK", "AGR-SZTAB"} and r["kategoria"] == "gmina" for r in data["sprzet"])


def test_zdarzenia_rows_carry_origin(tmp_path, start):
    port = _port(start())
    raw = _bundle(tmp_path).read_bytes()
    _req(port, "POST", "/api/import?plik=p.golab", raw, OCTET)

    rows = _req(port, "GET", "/api/zdarzenia")[2]["zdarzenia"]
    station = next(e for e in rows if e["node"] == "stacja-orlik")
    gmina = next(e for e in rows if e["node"] == "gmina")
    assert station["skad"]["jak"] == "pakiet"
    assert station["skad"]["kto"] == "stacja-orlik"
    assert station["skad"]["kategoria"] == "placowka"
    assert gmina["skad"]["kto"] == "gmina"
    assert gmina["skad"]["kategoria"] == "gmina"
