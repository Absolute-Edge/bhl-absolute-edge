"""Okno na żywo: stan JSON z klasami komórek z profilu, zgoda przez POST, ochrona Host/Origin."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from golab.acp.base import Approval
from golab.acp.plan import Step
from golab.profiles import load_profile
from golab.sync.okno import Okno

REPO = Path(__file__).resolve().parents[2]
JSON_HDR = {"Content-Type": "application/json"}


def _req(url: str, path: str, *, body: bytes | None = None, headers: dict | None = None, method: str | None = None):
    req = urllib.request.Request(url + path, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


@pytest.fixture
def okno():
    o = Okno("apteka-lipowa", "scripted", REPO / "data/gmina_v2/placowki/apteka-lipowa.xlsx",
             load_profile(REPO / "config/profiles/apteka.yaml"))
    url = o.start(0)
    yield o, url
    o.stop()


def _stan(url: str) -> dict:
    return json.loads(_req(url, "/stan")[2])


def _klasa(stan: dict, arkusz: str, wartosc: str) -> str:
    return next(c["k"] for a in stan["arkusze"] if a["nazwa"] == arkusz
                for w in a["wiersze"] for c in w["komorki"] if c["v"] == wartosc)


def test_stan_klasy_z_profilu(okno):
    _, url = okno
    stan = _stan(url)
    assert _klasa(stan, "Stany", "prad_z_sieci") == "wy"
    assert _klasa(stan, "Stany", "sprzedaz") == "zo"
    assert _klasa(stan, "Potrzeby", "uzasadnienie") == "zo"
    assert _klasa(stan, "Potrzeby", "kategoria") == "wy"
    assert stan["zostaje_gdzie"] == "w aptece"


def test_zdarzenia_z_lokatora(okno):
    o, url = okno
    o.events([("d3860bcb" + "0" * 56, "Stany!A2:D5")])
    assert _stan(url)["zdarzenia"] == [{"ev": "ev:d3860bcb", "arkusz": "Stany", "od": 2, "do": 5}]


def test_zgoda_pierwsza_odpowiedz_wygrywa(okno):
    o, url = okno
    approval = Approval(title="Pakiet do gminy", text="treść", details={"fields": ["ilosc"], "kept": ["sprzedaz"],
                        "signed": True, "encrypted": True}, on_allow=lambda: None, on_reject=lambda: None)
    d = o.ask(approval)
    assert _stan(url)["zgoda"]["wychodzi"] == ["ilosc"]
    status, _, body = _req(url, "/zgoda", body=b'{"decyzja": "allow"}', headers=JSON_HDR, method="POST")
    assert status == 200 and json.loads(body) == {"ok": True, "decyzja": "allow"}
    assert d.wait(1) == "allow"
    assert _req(url, "/zgoda", body=b'{"decyzja": "allow"}', headers=JSON_HDR, method="POST")[0] == 409
    assert d.set("reject") is False


def test_odrzuca_obcy_host_i_origin(okno):
    _, url = okno
    assert _req(url, "/stan", headers={"Host": "evil.example"})[0] == 403
    status, _, _ = _req(url, "/zgoda", body=b'{"decyzja": "allow"}', headers={**JSON_HDR, "Origin": "http://evil.example"},
                        method="POST")
    assert status == 403


def test_strona_glowna_ze_stanem_bez_wstrzykniecia(okno):
    o, url = okno
    o.finished("</script><script>alert(1)</script>", 1.0)
    status, headers, body = _req(url, "/")
    html = body.decode("utf-8")
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert "Zgoda" in html and "Apteka Lipowa" in html
    assert "alert(1)" in html and "<script>alert(1)" not in html


def test_kroki_po_kolei_i_zamkniete_po_turze(okno):
    o, _ = okno
    check = Step("Sprawdzę cytaty [ev:…] w odpowiedzi")
    o.plan([Step("Wczytuję Excel węzła", "completed"), check])
    assert o.state()["kroki"][-1]["start"] is None  # czeka, więc bez godziny
    o.plan([Step("Wczytuję Excel węzła", "completed"), Step("Model analizuje pytanie", "in_progress"),
            Step("Sprawdzam cytaty [ev:…]", "in_progress")])
    o.finished("Gotowe.", 1.0)
    kroki = o.state()["kroki"]
    assert all(k["status"] == "completed" and k["start"] and k["koniec"] for k in kroki)
    assert [k["start"] for k in kroki] == sorted(k["start"] for k in kroki)


def test_nazwa_w_naglowku():
    o = Okno("stacja-orlik", "scripted", REPO / "data/gmina_v2/placowki/apteka-lipowa.xlsx", None, "Stacja Orlen")
    assert o.state()["nazwa"] == "Stacja Orlen"
    assert Okno("stacja-orlik", "scripted", REPO / "data/gmina_v2/placowki/apteka-lipowa.xlsx", None).state()["nazwa"] == "Stacja Orlik"
