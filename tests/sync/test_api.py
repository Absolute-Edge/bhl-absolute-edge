"""Lokalne API (golab.sync.api) według docstringa modułu: bez sieci, bez Ollamy, klient stdlib."""

from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from golab.audit.blackbox import BlackBox
from golab.cli import build_parser
from golab.events.store import EventStore
from golab.llm.client import LLMUnavailable, Reply, ScriptedLLM, ToolCall
from golab.profiles import load_profile
from golab.schemas import Source
from golab.sync.api import make_server
from golab.sync.bundle import preview_export, write_bundle

PROFILE = str(Path(__file__).parents[2] / "config/profiles/stacja_paliw.yaml")
OCTET = {"Content-Type": "application/octet-stream"}
JSON_CT = {"Content-Type": "application/json"}


def _req(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, (json.loads(raw) if raw else None)
    finally:
        conn.close()


def _post_json(port, path, obj):
    return _req(port, "POST", path, json.dumps(obj).encode("utf-8"), JSON_CT)


def _events(db, **filters):
    store = EventStore(db, "gmina")
    try:
        return store.all(**filters)
    finally:
        store.close()


def _station_db(tmp_path: Path) -> str:
    db = tmp_path / "stacja.db"
    if db.exists():
        return str(db)
    store = EventStore(db, "stacja-orlik")
    store.new_event(
        "status",
        "stan_stacji",
        {"paliwo_on_litry": 8000, "dystrybutor_dziala": False, "cena_on": 7.19, "obroty_dzien": 41000},
        Source(file="data/stacja_orlik/stany.xlsx", locator="Stany!A2:C9"),
        "test",
    )
    store.close()
    return str(db)


def _bundle(tmp_path: Path, to: str = "gmina") -> Path:
    store = EventStore(_station_db(tmp_path), "stacja-orlik")
    try:
        bundle = preview_export(store, load_profile(PROFILE), to)
    finally:
        store.close()
    return write_bundle(bundle, tmp_path / "outbox")


class _DownLLM:
    model = "down"

    def chat(self, messages, tools=None, format=None):
        raise LLMUnavailable("brak")


@pytest.fixture
def start(tmp_path):
    servers = []

    def _start(llm=None, node="gmina", db=None, root=None):
        server = make_server(db or tmp_path / "gmina.db", node, port=0, keys_dir=str(tmp_path / "keys"), llm=llm, root=root or tmp_path)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server

    yield _start
    for server in servers:
        server.shutdown()
        server.server_close()


def _port(server) -> int:
    return server.server_address[1]


def test_snapshot_version_grows_after_import(tmp_path, start):
    port = _port(start())
    status, _, data = _req(port, "GET", "/api/snapshot")
    assert status == 200
    assert isinstance(data["wersja"], int) and {"teraz", "kolejka"} <= data.keys()

    path = _bundle(tmp_path)
    assert _req(port, "POST", "/api/import?plik=stacja.golab", path.read_bytes(), OCTET)[0] == 200
    assert _req(port, "GET", "/api/snapshot")[2]["wersja"] > data["wersja"]


def test_import_octet_stream_is_idempotent(tmp_path, start):
    srv = start()
    port = _port(srv)
    path = _bundle(tmp_path)

    status, _, data = _req(port, "POST", "/api/import?plik=stacja.golab", path.read_bytes(), OCTET)
    assert status == 200
    assert data == {"plik": "stacja.golab", "dodane": 1, "duplikaty": 0, "podpisany": False, "od": "stacja-orlik"}

    status, _, data = _req(port, "POST", "/api/import?plik=stacja.golab", path.read_bytes(), OCTET)
    assert status == 200 and data["dodane"] == 0 and data["duplikaty"] == 1

    (ev,) = _events(srv.db, node="stacja-orlik")
    assert ev.value["paliwo_on_litry"] == 8000 and "cena_on" not in ev.value


def test_import_json_path(tmp_path, start):
    port = _port(start())
    path = _bundle(tmp_path)
    status, _, data = _post_json(port, "/api/import", {"path": str(path)})
    assert status == 200 and data["dodane"] == 1 and data["plik"] == path.name


def test_import_rejects_bad_bundles_without_writing(tmp_path, start):
    srv = start()
    port = _port(srv)

    status, _, data = _req(port, "POST", "/api/import?plik=zly.golab", b"to nie jest pakiet", OCTET)
    assert status == 400 and data["odrzucony"] is True and data["blad"]
    assert _events(srv.db) == []

    other = _bundle(tmp_path, to="inna-gmina")  # pakiet adresowany do innego węzła
    status, _, data = _req(port, "POST", "/api/import?plik=inna.golab", other.read_bytes(), OCTET)
    assert status == 400 and data["odrzucony"] is True
    assert _events(srv.db) == []

    status, _, data = _post_json(port, "/api/import", {"path": "/nie/ma/takiego.golab"})
    assert status == 400 and data["odrzucony"] is True


def test_zapytaj_input_validation(start):
    port = _port(start(llm=ScriptedLLM([Reply("Nie powinno dojść.")])))
    url = "/api/zapytaj"
    assert _req(port, "POST", url, b"{nie json", JSON_CT)[0] == 400
    assert _req(port, "POST", url, b"[1]", JSON_CT)[0] == 400
    assert _req(port, "POST", url, b"{}", JSON_CT)[0] == 400
    assert _req(port, "POST", url, b"pytanie", {"Content-Type": "text/plain"})[0] == 415
    status, _, _ = _req(port, "POST", url, b"{}", {"Content-Type": "application/json", "Content-Length": "10000000"})
    assert status == 413
    assert _req(port, "GET", "/nie/ma/takiego")[0] == 404
    assert _req(port, "POST", "/nie/ma/takiego", b"{}", JSON_CT)[0] == 404


def test_zapytaj_returns_answer_with_fake_llm(start):
    llm = ScriptedLLM([Reply("", [ToolCall("fuel_ledger", {})]), Reply("Brak tankowań.")])
    port = _port(start(llm=llm))
    status, _, data = _post_json(port, "/api/zapytaj", {"pytanie": "Ile tankowań?"})
    assert status == 200
    assert "Brak tankowań" in data["odpowiedz"]
    assert isinstance(data["zweryfikowana"], bool)
    assert isinstance(data["cytaty"], list)


def test_zapytaj_citations_come_from_tool_results(tmp_path, start):
    llm = ScriptedLLM([Reply("", [ToolCall("find_blocked_resources", {})]),
                       Reply("Stacja Orlik ma paliwo, a dystrybutor nie działa.")])
    port = _port(start(llm=llm))
    assert _req(port, "POST", "/api/import?plik=stacja.golab", _bundle(tmp_path).read_bytes(), OCTET)[0] == 200

    status, _, data = _post_json(port, "/api/zapytaj", {"pytanie": "Która stacja stoi?"})
    assert status == 200 and data["cytaty"]
    for c in data["cytaty"]:
        assert {"id", "plik", "miejsce", "wezel"} <= c.keys()
    assert data["cytaty"][0]["wezel"] == "stacja-orlik"
    assert data["zrodla"] == [f"ev:{c['id'][:8]}" for c in data["cytaty"]]
    assert data["zrodla"][0] in data["odpowiedz"]


def test_zapytaj_lists_tools_and_validation(start):
    llm = ScriptedLLM([Reply("", [ToolCall("fuel_ledger", {})]), Reply("", [ToolCall("propose_fuel_plan", {"hours": -1})]),
                       Reply("Wydano 999 l."), Reply("Wydano 999 l.")])
    port = _port(start(llm=llm))

    status, _, data = _post_json(port, "/api/zapytaj", {"pytanie": "Ile wydano?"})

    assert status == 200
    ledger, plan = data["narzedzia"][-2:]
    assert ledger == {"nazwa": "fuel_ledger", "tytul": "Sprawdzam ewidencję tankowań", "argumenty": {},
                      "czas_ms": ledger["czas_ms"], "blad": None}
    assert isinstance(ledger["czas_ms"], int) and ledger["czas_ms"] >= 0
    assert plan["argumenty"] == {"hours": -1} and "Złe argumenty" in plan["blad"]
    assert data["walidacja"]["zweryfikowana"] is False is data["zweryfikowana"]
    assert any("999" in p for p in data["walidacja"]["problemy"])


def test_zapytaj_returns_503_when_model_is_down(start):
    port = _port(start(llm=_DownLLM()))
    status, _, data = _post_json(port, "/api/zapytaj", {"pytanie": "Co z paliwem?"})
    assert status == 503 and "niedostępny" in data["blad"]


def test_zapytaj_cannot_approve_plan(tmp_path, start):
    llm = ScriptedLLM([Reply("", [ToolCall("propose_fuel_plan", {})]), Reply("", [ToolCall("approve_plan", {})]), Reply("Nic.")])
    # Korzeń repo: pętla wczytuje agregaty gminy, więc plan nie jest pusty i approve_plan dochodzi do okna zgody.
    srv = start(llm=llm, root=Path(__file__).parents[2])
    port = _port(srv)
    assert _req(port, "POST", "/api/import?plik=stacja.golab", _bundle(tmp_path).read_bytes(), OCTET)[0] == 200

    status, _, _ = _post_json(port, "/api/zapytaj", {"pytanie": "Zatwierdź plan."})
    assert status == 200
    assert [e for e in _events(srv.db, subject="plan_paliwowy") if e.value.get("status") == "approved"] == []
    box = BlackBox(srv.db, "gmina")
    decisions = [e["payload"]["decision"] for e in box.recent(50) if e["kind"] == "permission_decision"]
    box.close()
    assert decisions == ["cancelled"]


def test_cors_and_host_rules(start):
    port = _port(start())
    status, headers, _ = _req(port, "OPTIONS", "/api/zapytaj", headers={"Origin": "http://localhost:5173"})
    assert status == 204
    assert headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "POST" in headers["access-control-allow-methods"]

    status, headers, _ = _req(port, "GET", "/api/snapshot", headers={"Origin": "null"})
    assert status == 200 and headers["access-control-allow-origin"] == "null"

    status, headers, _ = _req(port, "GET", "/api/snapshot", headers={"Origin": "http://127.0.0.1:3000"})
    assert status == 200 and headers["access-control-allow-origin"] == "http://127.0.0.1:3000"

    status, headers, _ = _req(port, "GET", "/api/snapshot", headers={"Origin": "https://evil.example"})
    assert status == 403 and "access-control-allow-origin" not in headers

    status, _, _ = _req(port, "GET", "/api/snapshot", headers={"Host": "evil.example"})
    assert status == 403


def test_serve_default_port():
    args = build_parser().parse_args(["serve", "--db", "x.db", "--node", "gmina"])
    assert args.port == 8765


def test_snapshot_meta_after_import(tmp_path, start, monkeypatch):
    monkeypatch.setenv("GOLAB_OPERATOR", "wójt")
    monkeypatch.delenv("GOLAB_BACKUP_DIR", raising=False)
    port = _port(start())
    data = _req(port, "GET", "/api/snapshot")[2]
    assert data["zasoby"] == []
    assert data["meta"] == {"operator": "wójt", "ostatni_import": None, "ostatnia_kopia": None}

    _req(port, "POST", "/api/import?plik=stacja.golab", _bundle(tmp_path).read_bytes(), OCTET)
    meta = _req(port, "GET", "/api/snapshot")[2]["meta"]
    assert meta["ostatni_import"]["nadawca"] == "stacja-orlik" and meta["ostatni_import"]["plik"] == "stacja.golab"
    assert meta["ostatni_import"]["czas"] and meta["ostatnia_kopia"]["czas"]  # import robi kopię przed zapisem
    assert meta["ostatnia_kopia"]["gdzie"] == str(tmp_path / "backup")


def test_zasoby_map_graph_nodes_to_facilities(tmp_path):
    from datetime import datetime

    from golab.sync.api import _zasoby

    store = EventStore(tmp_path / "gmina.db", "gmina")
    for gid, node in (("AGR-P3", "wodociag"), ("AGR-ZK", "gmina")):
        store.new_event("status", "agregat", {"id": gid, "node": node}, Source(file="agregaty.xlsx", locator="A2"), "test")
    edges = [("AGR-ZK", "stacja-orlik"), ("AGR-P3", "P3"), ("P3", "Z2"), ("Z2", "os-lesne"), ("SIEC", "apteka")]
    snap = {"placowki": [{"id": p} for p in ("wodociag", "gmina", "stacja-orlik", "os-lesne", "apteka")],
            "zaleznosci": [{"od": a, "do": b} for a, b in edges]}
    got = {r["id"]: r["node"] for r in _zasoby(store, snap, datetime.now().astimezone())}
    store.close()
    # P3 i Z2 dziedziczą po AGR-P3; SIEC sąsiaduje tylko z placówką, więc zostaje bez właściciela.
    assert got == {"AGR-P3": "wodociag", "AGR-ZK": "gmina", "P3": "wodociag", "Z2": "wodociag"}
