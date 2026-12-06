"""#191: „Wyjaśnij wpis” w /api/zapytaj – pole "ev" albo zdanie z przycisku, explain_event wołany przez kod, 400 przy złym id."""

from __future__ import annotations

import http.client
import json
import threading

import pytest

from golab.events.store import EventStore
from golab.ingest.meldunki import AUTHOR
from golab.llm.client import Reply, ScriptedLLM
from golab.schemas import EventType, Source
from golab.sync.api import make_server


def _post(port, obj):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST", "/api/zapytaj", body=json.dumps(obj).encode("utf-8"), headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read())
    finally:
        conn.close()


def _report(store, kanal, przekazal, wartosc, row):
    value = {"jednostka": "szpital-pow", "typ": "stan_szpitala", "pole": "paliwo_l", "kanal": kanal, "wiarygodnosc": "srednia",
             "wartosc": wartosc, "jm": "l", "przekazal": przekazal}
    return store.new_event(EventType.status, "stan_szpitala", value, Source(file="data/gmina_v2/meldunki.xlsx",
                                                                             locator=f"Meldunki!A{row}:H{row}"), AUTHOR)


@pytest.fixture
def gmina(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    radio = _report(store, "radio", "dyżurny", 530.0, 4)
    phone = _report(store, "telefon", "administracja", 600.0, 6)
    store.close()
    return tmp_path, radio, phone


@pytest.fixture
def start(gmina):
    tmp, *_ = gmina
    servers = []

    def _start(llm, node="gmina"):
        server = make_server(tmp / "gmina.db", node, port=0, keys_dir=str(tmp / "keys"), llm=llm, root=tmp)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server.server_address[1]

    yield _start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_ev_runs_explain_event_and_returns_the_entry(gmina, start):
    _, radio, phone = gmina
    short = radio.id[:8]
    llm = ScriptedLLM([Reply(f"Szpital zgłosił przez radio 530 l paliwa [ev:{short}], telefonicznie 600 l [ev:{phone.id[:8]}]; "
                             "przyjęliśmy 530 l. Pewność jest średnia.")])
    status, data = _post(start(llm), {"ev": f"ev:{short}"})

    assert status == 200 and data["zweryfikowana"] is True
    assert data["narzedzia"][0]["nazwa"] == "explain_event" and data["narzedzia"][0]["tytul"] == f"Wyjaśniam wpis {short}"
    assert data["zrodla"][0] == f"ev:{short}"
    wpis = data["wpis"]
    assert wpis["id"] == radio.id and wpis["ev"] == f"ev:{short}"
    assert wpis["pochodzenie"]["jak"] == "radio" and wpis["pochodzenie"]["wiarygodnosc"] == "srednia"
    assert wpis["pochodzenie"]["opis"] == "według meldunku służby szpital-pow przez radio, przekazał dyżurny, pewność średnia"
    # Model dostał pytanie i od razu wynik explain_event, zanim cokolwiek napisał.
    first = llm.requests[0]
    assert f"[ev:{short}]" in first[-3]["content"] and first[-2]["tool_calls"][0]["function"]["name"] == "explain_event"
    tool = json.loads(first[-1]["content"])
    assert "Skąd: według meldunku służby szpital-pow" in tool["wynik"] and "przyjęliśmy 530 l" in tool["wynik"]


def test_button_sentence_in_question_is_recognised(gmina, start):
    _, radio, _ = gmina
    llm = ScriptedLLM([Reply("To meldunek szpitala o paliwie.")])
    status, data = _post(start(llm), {"pytanie": f"Wyjaśnij wpis ev:{radio.id[:8]}"})
    assert status == 200 and data["wpis"]["id"] == radio.id
    assert llm.requests[0][-3]["content"] == f"Wyjaśnij wpis ev:{radio.id[:8]}"


def test_question_without_ev_has_no_entry(start):
    status, data = _post(start(ScriptedLLM([Reply("Nie wiem.")])), {"pytanie": "Co nowego?"})
    assert status == 200 and data["wpis"] is None


@pytest.mark.parametrize("body, match", [
    ({"ev": "szpital"}, "musi być id wpisu"),
    ({"ev": 12345678}, "musi być id wpisu"),
    ({"ev": "abc"}, "musi być id wpisu"),
    ({"ev": "ffffffff"}, "Nie ma wpisu ev:ffffffff"),
    ({"pytanie": "Wyjaśnij wpis ev:ffffffff"}, "Nie ma wpisu ev:ffffffff"),
])
def test_bad_or_unknown_ev_is_400(start, body, match):
    status, data = _post(start(ScriptedLLM([Reply("Nie powinno dojść.")])), body)
    assert status == 400 and match in data["blad"]


def test_facility_node_cannot_explain(gmina, start):
    _, radio, _ = gmina
    status, data = _post(start(ScriptedLLM([Reply("x")]), node="stacja-orlik"), {"ev": radio.id})
    assert status == 400 and "węźle gminy" in data["blad"]
