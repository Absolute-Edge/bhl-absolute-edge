"""#103 plan_routes: sieć dróg z objazdem zablokowanego odcinka, karty tras, kurs patrolu po mapie niewiedzy."""

from datetime import datetime, timedelta, timezone

import pytest

from golab.events.store import EventStore
from golab.ingest.meldunki import AUTHOR as REPORTS_AUTHOR
from golab.logistics import match_resources
from golab.logistics.roads import effective_roads, road_network
from golab.logistics.routes import POSTOJ_MIN, plan_patrol, plan_routes
from golab.schemas import Source, make_event

CET = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 6, 8, 15, tzinfo=CET)
# Pomiary dróg względem prawdziwego zegara: measured_at traktuje czas z przyszłości jak brak pomiaru i bierze ts zapisu.
REAL_NOW = datetime.now(CET).replace(microsecond=0)
MEASURED = REAL_NOW - timedelta(hours=2)

#  osp-lesna ─D-1 5─ W3 ─D-12 12 ✗─ W7 ─D-15 6─ szpital-pow
#  stacja-orlik ─D-2 8─┤ └─D-7 20─ W5 ─D-8 17─┘
#  wodociag ─D-3 7─────┤          └─D-4 10─ dps-lesna
#  kpp ─D-5 4──────────┘
ROADS = [
    ("osp-lesna", "W3", "D-1", 5, "przejezdna"),
    ("stacja-orlik", "W3", "D-2", 8, "przejezdna"),
    ("wodociag", "W3", "D-3", 7, "przejezdna"),
    ("kpp", "W3", "D-5", 4, "przejezdna"),
    ("W3", "W7", "D-12", 12, "zablokowana"),
    ("W3", "W5", "D-7", 20, "ograniczona"),
    ("W5", "W7", "D-8", 17, "przejezdna"),
    ("W7", "szpital-pow", "D-15", 6, "przejezdna"),
    ("dps-lesna", "W5", "D-4", 10, "przejezdna"),
]


def _add(store, node, subject, value, author="ingest_source"):
    ev = make_event(node, len(store.all(node=node)) + 1, "status", subject, value,
                    Source(file="drogi.xlsx", locator="A2"), author)
    store.append(ev)
    return ev


def _road(store, od, do, odcinek, czas, stan, measured=MEASURED):
    return _add(store, "gmina", "droga", {"od": od, "do": do, "odcinek": odcinek, "czas_min": czas, "stan": stan,
                                          "czas_pomiaru": measured.isoformat(), "zrodlo": "gmina"})


@pytest.fixture
def store(tmp_path):
    s = EventStore(tmp_path / "gmina.db", node="gmina")
    yield s
    s.close()


@pytest.fixture
def roads(store):
    for row in ROADS:
        _road(store, *row)
    return road_network(store, REAL_NOW)


def at(h, m):
    return datetime(2026, 12, 6, h, m, tzinfo=CET)


def test_blocked_road_is_detoured(roads):
    assert roads("stacja-orlik", "szpital-pow") == 8 + 20 + 17 + 6
    assert roads.path("stacja-orlik", "szpital-pow") == ["D-2", "D-7", "D-8", "D-15"]
    assert [r.odcinek for r in roads.zablokowane] == ["D-12"]


def test_open_road_is_shorter(store):
    for od, do, odcinek, czas, _ in ROADS:
        _road(store, od, do, odcinek, czas, "przejezdna")
    roads = road_network(store, REAL_NOW)
    assert roads.path("stacja-orlik", "szpital-pow") == ["D-2", "D-12", "D-15"]


def test_newer_police_report_blocks_segment(store):
    for od, do, odcinek, czas, _ in ROADS:
        _road(store, od, do, odcinek, czas, "przejezdna")
    report = _add(store, "gmina", "droga", {"jednostka": "KPP", "typ": "droga", "kanal": "radio", "pole": "D-12",
                                            "wartosc": "zablokowana", "wiarygodnosc": "srednia",
                                            "czas_pomiaru": (REAL_NOW - timedelta(minutes=25)).isoformat()}, author=REPORTS_AUTHOR)
    roads = road_network(store, REAL_NOW)
    assert "D-12" not in roads.path("stacja-orlik", "szpital-pow")
    assert report.id in roads.zablokowane[0].event_ids


def test_older_report_does_not_override_newer_row(store):
    _add(store, "gmina", "droga", {"jednostka": "KPP", "typ": "droga", "kanal": "radio", "pole": "D-12",
                                   "wartosc": "zablokowana", "wiarygodnosc": "srednia",
                                   "czas_pomiaru": (REAL_NOW - timedelta(hours=3)).isoformat()}, author=REPORTS_AUTHOR)
    _road(store, "W3", "W7", "D-12", 12, "przejezdna", measured=REAL_NOW - timedelta(hours=1))
    assert road_network(store, REAL_NOW).zablokowane == []


def _by_code(store):
    return {r["odcinek"]: r for r in effective_roads(store, REAL_NOW)}


def test_effective_roads_report_opens_blocked_segment(store):
    rows = {row[2]: _road(store, *row) for row in ROADS}
    measured = REAL_NOW - timedelta(minutes=25)
    report = _add(store, "gmina", "droga", {"jednostka": "KPP", "typ": "droga", "kanal": "radio", "pole": "D-12",
                                            "wartosc": "przejezdna", "wiarygodnosc": "srednia",
                                            "czas_pomiaru": measured.isoformat()}, author=REPORTS_AUTHOR)

    d12 = _by_code(store)["D-12"]

    assert (d12["od"], d12["do"], d12["czas_min"], d12["stan"]) == ("W3", "W7", 12.0, "przejezdna")
    assert d12["czas_pomiaru"] == measured.isoformat()
    assert d12["zrodla"] == ["ev:" + rows["D-12"].id[:8], "ev:" + report.id[:8]]
    assert _by_code(store)["D-7"]["stan"] == "ograniczona"


def test_effective_roads_older_report_does_not_override_newer_row(store):
    _add(store, "gmina", "droga", {"jednostka": "KPP", "typ": "droga", "kanal": "radio", "pole": "D-12",
                                   "wartosc": "zablokowana", "wiarygodnosc": "srednia",
                                   "czas_pomiaru": (REAL_NOW - timedelta(hours=3)).isoformat()}, author=REPORTS_AUTHOR)
    measured = REAL_NOW - timedelta(hours=1)
    row = _road(store, "W3", "W7", "D-12", 12, "przejezdna", measured=measured)

    d12 = _by_code(store)["D-12"]

    assert d12["stan"] == "przejezdna"
    assert d12["czas_pomiaru"] == measured.isoformat()
    assert d12["zrodla"] == ["ev:" + row.id[:8]]


def test_foreign_node_and_unreadable_rows_are_skipped(store):
    ev = make_event("stacja-orlik", 1, "status", "droga",
                    {"od": "A", "do": "B", "odcinek": "D-99", "czas_min": 1, "stan": "przejezdna"},
                    Source(file="x.xlsx", locator="A2"), "ingest_source")
    store.append(ev)
    _road(store, "A", "C", "D-98", None, "przejezdna")
    roads = road_network(store, REAL_NOW)
    assert roads.roads == []
    assert any("D-98" in w for w in roads.ostrzezenia)
    assert any("stacja-orlik" in w for w in roads.ostrzezenia)


def test_roads_work_as_travel_for_match_resources(roads):
    need = {"id": "need-szp", "node": "szpital-pow", "kategoria": "ON", "ilosc": 300, "jm": "l",
            "termin": at(11, 55).isoformat()}
    offer = {"id": "off-orl", "node": "stacja-orlik", "zasob": "ON", "ilosc_oferowana": 8000, "jm": "l"}
    result = match_resources([need], [offer], roads, now=NOW)
    assert result.data["przydzialy"][0]["przyjazd"] == (NOW + timedelta(minutes=51)).isoformat()


def _osp(termin):
    return {"id": "OSP-1", "baza": "osp-lesna", "ladownosc": 300, "jm": "l", "przystanki": [
        {"node": "szpital-pow", "termin": termin.isoformat(), "zostaw": [{"zasob": "ON", "ilosc": 300, "jm": "l"}],
         "zrodla": ["ev:need-szp"], "event_ids": ["need-szp-full"]},
        {"node": "stacja-orlik", "zabierz": [{"zasob": "ON", "ilosc": 300, "jm": "l"}]},
    ]}


def test_route_card_picks_up_before_delivery_and_detours(roads):
    result = plan_routes([_osp(at(11, 55))], roads, now=NOW)

    assert result.data["niewykonalne"] == []
    card = result.data["trasy"][0]
    orlik, szpital = card["przystanki"]
    assert (orlik["node"], szpital["node"]) == ("stacja-orlik", "szpital-pow")
    assert orlik["przyjazd"] == at(8, 28).isoformat()
    assert orlik["co"] == "pobierz 300 l ON"
    assert orlik["zapas_min"] is None
    arrival = at(8, 28) + timedelta(minutes=POSTOJ_MIN + 51)
    assert szpital["przyjazd"] == arrival.isoformat()
    assert szpital["zapas_min"] == int((at(11, 55) - arrival).total_seconds() // 60)
    assert szpital["co"] == "zostaw 300 l ON"
    assert szpital["przez"] == ["D-2", "D-7", "D-8", "D-15"]
    assert "need-szp-full" in result.event_ids
    assert any(r.event_ids[0] in result.event_ids for r in roads.zablokowane)
    assert "D-12" in result.summary and "[ev:need-szp]" in result.summary


def test_no_feasible_route_says_until_when(roads):
    result = plan_routes([_osp(at(9, 0))], roads, now=NOW)

    assert result.data["trasy"] == []
    powod = result.data["niewykonalne"][0]["powod"]
    earliest = at(8, 28) + timedelta(minutes=POSTOJ_MIN + 51)
    assert powod == f"OSP-1: nie da się do 09:00 – szpital-pow najwcześniej {earliest:%H:%M}"


def test_capacity_and_unreachable_stops_are_reported(store, roads):
    small = _osp(at(11, 55)) | {"ladownosc": 200}
    lost = {"id": "BUS-1", "baza": "osp-lesna", "przystanki": [{"node": "nieznana"}]}
    result = plan_routes([small, lost], roads, now=NOW)

    powody = [n["powod"] for n in result.data["niewykonalne"]]
    assert "300 l > ładowność 200 l" in powody[0]
    assert powody[1].startswith("BUS-1: brak dojazdu z osp-lesna do nieznana")


def _spot(node, klasa, akcja_typ="patrol"):
    return {"node": node, "klasa": klasa, "akcja_typ": akcja_typ, "opis": f"{node}: nigdy nie meldował",
            "zrodla": [f"ev:{node[:8]}"]}


def test_patrol_collects_two_packets_and_returns_in_time(roads):
    kpp1 = {"id": "KPP-1", "baza": "kpp", "dostepny_od": at(9, 0).isoformat(), "dostepny_do": at(11, 0).isoformat()}
    spots = [_spot("dps-lesna", "A"), _spot("dps-lesna", "A"), _spot("wodociag", "B"), _spot("szpital-pow", "A", "radio")]

    result = plan_patrol(kpp1, spots, roads, now=NOW)

    card = result.data["trasy"][0]
    assert sorted(p["node"] for p in card["przystanki"]) == ["dps-lesna", "wodociag"]
    assert card["wyjazd"] == at(9, 0).isoformat()
    assert datetime.fromisoformat(card["powrot"]["przyjazd"]) <= at(11, 0)
    dps = next(p for p in card["przystanki"] if p["node"] == "dps-lesna")
    assert dps["co"] == "zabierz pakiet: dps-lesna: nigdy nie meldował"
    assert dps["zrodla"] == ["ev:dps-lesn", *roads.sources(dps["przez"])]
    assert result.data["pominiete"] == []


def test_patrol_keeps_heavier_class_when_time_is_short(roads):
    kpp1 = {"id": "KPP-1", "baza": "kpp", "dostepny_od": at(9, 0).isoformat(), "dostepny_do": at(10, 30).isoformat()}
    result = plan_patrol(kpp1, [_spot("wodociag", "B"), _spot("dps-lesna", "A")], roads, now=NOW)

    assert [p["node"] for p in result.data["trasy"][0]["przystanki"]] == ["dps-lesna"]
    assert result.data["pominiete"] == [{"node": "wodociag", "powod": "nie zdąży wrócić do 10:30"}]


def test_patrol_with_no_time_for_any_stop(roads):
    kpp1 = {"id": "KPP-1", "baza": "kpp", "dostepny_od": at(9, 0).isoformat(), "dostepny_do": at(9, 20).isoformat()}
    result = plan_patrol(kpp1, [_spot("dps-lesna", "A")], roads, now=NOW)

    assert result.data["trasy"] == []
    assert result.data["niewykonalne"] == [{"pojazd": "KPP-1", "powod": "KPP-1: żadna placówka nie mieści się w kursie do 09:20"}]
