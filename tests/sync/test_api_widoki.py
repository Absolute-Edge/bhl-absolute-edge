"""Adresy GET dla zakładek dashboardu: ewidencja, czarna skrzynka, pakiety, placówka (tylko odczyt)."""

from __future__ import annotations

from golab.audit.blackbox import BlackBox
from test_api import OCTET, _bundle, _port, _req, _station_db, start  # noqa: F401 (start to fixture)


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


def test_unknown_get_is_still_404(start):
    assert _req(_port(start()), "GET", "/api/nie-ma")[0] == 404
