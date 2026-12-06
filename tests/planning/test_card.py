"""#183 node_card: karta jednostki (rejestr, stany, termin, zależności, kolejka, ostatni pakiet), każdy fakt z ev:."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from v2_store import build_v2

from golab.planning.card import node_card


@pytest.fixture(scope="module")
def v2(tmp_path_factory):
    store, teraz = build_v2(tmp_path_factory.mktemp("v2"))
    yield store, teraz
    store.close()


def evs(items):
    return all(z.startswith("ev:") for it in items for z in ([it["zrodlo"]] if "zrodlo" in it else it["zrodla"]))


def test_facility_card_has_registry_states_and_last_bundle(v2):
    store, teraz = v2
    d = node_card(store, "apteka-lipowa", teraz).data

    assert d["placowka"]["nazwa"] == "Apteka przy ul. Lipowej" and d["placowka"]["klasa"] == "A"
    assert d["placowka"]["ludzie"] == 140 and d["placowka"]["zrodla"]
    stany = {s["pole"]: s for s in d["stany"]}
    assert stany["lodowka_dziala"]["wartosc"] is False
    assert stany["zapas chlod"]["wartosc"] == 4.5 and stany["zapas chlod"]["jm"] == "h"
    assert stany["zapas insulina"]["jm"] == "op."
    assert all(s["czas_pomiaru"] for s in d["stany"]) and evs(d["stany"])
    assert d["ostatni_pakiet"]["od"] == "apteka-lipowa" and d["ostatni_pakiet"]["zrodla"]


def test_card_has_deadline_dependencies_and_queue(v2):
    store, teraz = v2
    d = node_card(store, "apteka-lipowa", teraz).data

    assert datetime.fromisoformat(d["termin"]["termin_min"]) == teraz + timedelta(hours=3, minutes=45)
    assert d["termin"]["przyczyna"]
    zalezy = {z["od"]: z for z in d["zalezy_od"]}
    assert set(zalezy) == {"Z1", "SIEC"} and zalezy["SIEC"]["bufor_h"] == 4 and evs(d["zalezy_od"])
    assert d["dla"] == []
    assert any(k["node"] == "apteka-lipowa" for k in d["kolejka"]) and evs(d["kolejka"])


def test_graph_node_card_shows_who_depends_on_it(v2):
    store, teraz = v2
    d = node_card(store, "Z1", teraz).data

    assert {z["do"] for z in d["dla"]} == {"os-rynek", "apteka-lipowa", "szkola-2"}
    assert [z["od"] for z in d["zalezy_od"]] == ["SUW-1"]
    assert d["placowka"] is None and d["termin"]["termin_min"]


def test_reports_from_radio_are_states_of_the_unit(v2):
    store, teraz = v2
    stany = {s["pole"]: s for s in node_card(store, "szpital-pow", teraz).data["stany"]}

    assert stany["prad_sieciowy"]["wartosc"] is False and stany["prad_sieciowy"]["zrodlo"].startswith("ev:")
    assert "AGR-SZP-POW paliwo_litry" in stany


def test_unknown_node_is_a_readable_error(v2):
    store, teraz = v2
    res = node_card(store, "nie-ma-takiej", teraz)

    assert res.data["blad"] and "nie-ma-takiej" in res.summary and res.event_ids == []


def test_every_cited_ev_is_in_event_ids(v2):
    """Walidator cytatów sprawdza [ev:…] względem event_ids, więc karta nie może cytować spoza nich."""
    from golab.planning.card import _refs

    store, teraz = v2
    for node in ("apteka-lipowa", "szpital-pow", "dps-lesna", "Z1"):
        res = node_card(store, node, teraz)
        short = {i[:8] for i in res.event_ids}
        assert {r[3:] for r in _refs(res.data)} <= short, node
