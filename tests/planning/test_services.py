"""#189 snapshot.sluzby: rejestr służb i meldunki (łączenie kanałów, sprzeczności) oraz kategoria placówek."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from golab.ingest.meldunki import AUTHOR, CREDIBILITY
from golab.planning.situation import situation_overview, situation_snapshot
from golab.schemas import EventType, Source

NOW = datetime.now(UTC).replace(microsecond=0)
SRC = Source(file="data/gmina_v2/sluzby.xlsx", locator="Sluzby!A2:E2")
REP = Source(file="data/gmina_v2/meldunki.xlsx", locator="Meldunki!A2:I2")


def service(store, sid, rodzaj, nazwa=None):
    return store.new_event(EventType.status, "sluzba_rejestr", {"id": sid, "nazwa": nazwa or sid, "rodzaj": rodzaj,
                                                                 "baza": "W2", "kanal_kontaktu": "radio"}, SRC, "ingest_source")


def placowka(store, fid, typ, klasa="A"):
    return store.new_event(EventType.status, "placowka_rejestr", {"id": fid, "nazwa": fid, "typ": typ, "klasa": klasa,
                                                                  "ludzie": 10}, SRC, "ingest_source")


def report(store, jednostka, typ, pole, wartosc, kanal="radio", ago_min=30):
    type_, subject = (EventType.resource, "kurier") if typ == "kurier" else (EventType.status, typ)
    value = {"jednostka": jednostka, "typ": typ, "pole": pole, "wartosc": wartosc, "kanal": kanal,
             "wiarygodnosc": CREDIBILITY[kanal], "czas_pomiaru": (NOW - timedelta(minutes=ago_min)).isoformat()}
    return store.new_event(type_, subject, value, REP, AUTHOR)


def by_id(rows):
    return {r["id"]: r for r in rows}


def test_service_from_registry_with_resources_and_courier(empty_store):
    s = empty_store
    service(s, "wot", "wojsko", "Wojsko, pododdział WOT")
    a = report(s, "wot", "zasoby_sluzby", "transport_paliwa_l", 2000.0, ago_min=90)
    b = report(s, "wot", "zasoby_sluzby", "pojazdy_dostepne", 2.0, ago_min=30)
    k = report(s, "wot", "kurier", "dostepny", True, ago_min=30)

    wot = by_id(situation_snapshot(s, NOW)["sluzby"])["wot"]

    assert (wot["nazwa"], wot["rodzaj"]) == ("Wojsko, pododdział WOT", "wojsko")
    assert wot["zasoby"] == {"transport_paliwa_l": 2000.0, "pojazdy_dostepne": 2.0}
    assert wot["kurier"] == {"dostepny": True, "wyjazd": None, "powrot": None}
    assert wot["ostatni_meldunek"] == (NOW - timedelta(minutes=30)).isoformat() and wot["wiek_h"] == 0.5
    assert wot["kanaly"] == ["radio"] and wot["wiarygodnosc"] == "srednia"
    assert wot["sprzecznosci"] == []
    assert {"ev:" + e.id[:8] for e in (a, b, k)} <= set(wot["zrodla"])


def test_conflicting_channels_are_listed_with_sources(empty_store):
    s = empty_store
    service(s, "szpital-pow", "szpital")
    r = report(s, "szpital-pow", "stan_szpitala", "paliwo_l", 53.0, "radio", ago_min=40)
    t = report(s, "szpital-pow", "stan_szpitala", "paliwo_l", 60.0, "telefon", ago_min=35)

    szp = by_id(situation_snapshot(s, NOW)["sluzby"])["szpital-pow"]

    (c,) = szp["sprzecznosci"]
    assert c["pole"] == "paliwo_l" and c["przyjeta"] == 53.0
    assert {(w["kanal"], w["wartosc"], w["ev"]) for w in c["wersje"]} == {
        ("radio", 53.0, "ev:" + r.id[:8]), ("telefon", 60.0, "ev:" + t.id[:8])}
    assert szp["stan"] == {"paliwo_l": 53.0} and szp["kanaly"] == ["radio", "telefon"]


def test_unit_known_only_from_reports_is_still_listed(empty_store):
    """Przed sluzby.xlsx (#188) OSP i KPP są tylko w meldunkach: lista ich nie gubi."""
    report(empty_store, "osp-lesna", "zasoby_sluzby", "agregat_kw", 12.0)

    osp = by_id(situation_snapshot(empty_store, NOW)["sluzby"])["osp-lesna"]

    assert osp["nazwa"] == "osp-lesna" and osp["rodzaj"] is None and osp["zasoby"] == {"agregat_kw": 12.0}


def test_service_without_reports_has_unknown_age(empty_store):
    service(empty_store, "sar", "sar")

    sar = by_id(situation_snapshot(empty_store, NOW)["sluzby"])["sar"]

    assert sar["ostatni_meldunek"] is None and sar["wiek_h"] is None and sar["kurier"] is None
    assert sar["zrodla"] and sar["zasoby"] == {}


def test_facility_category(empty_store):
    s = empty_store
    for fid, typ in [("gmina", "gmina"), ("dps-lesna", "dps"), ("szpital-pow", "szpital")]:
        placowka(s, fid, typ)
    service(s, "szpital-pow", "szpital")

    places = by_id(situation_snapshot(s, NOW)["placowki"])

    assert places["gmina"]["kategoria"] == "gmina"
    assert places["dps-lesna"]["kategoria"] == "placowka"
    assert places["szpital-pow"]["kategoria"] == "sluzba" and places["szpital-pow"]["klasa"] == "A"


def test_service_sources_are_cited(empty_store):
    s = empty_store
    reg = service(s, "kpp", "policja")
    rep = report(s, "kpp", "kurier", "dostepny", True)

    ids = situation_overview(s, NOW).event_ids

    assert reg.id in ids and rep.id in ids
