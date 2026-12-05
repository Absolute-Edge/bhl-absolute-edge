"""#94 forecast_stock: czas do wyczerpania dowolnego zasobu jako godzina zegarowa z zakresem."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from golab.planning.stock import forecast_stock, stock_deadlines
from golab.schemas import Source, make_event

# „Teraz” z prawdziwego zegara: czas pomiaru z przyszłości jest odrzucany (#76), więc stała data by się zestarzała.
NOW = datetime.now(UTC).replace(microsecond=0)
SRC = Source(file="karta.xlsx", locator="Zapasy!A2:G2")


def zapas(store, node, value, measured=NOW - timedelta(hours=1), ts=None):
    value = {**value, "czas_pomiaru": measured.isoformat()} if measured else value
    ev = make_event(node, len(store.all(node=node)) + 1, "status", "zapas", value, SRC, "ingest_source", ts=ts)
    store.append(ev)
    return ev


def by_key(result):
    return {(r["node"], r["zasob"]): r for r in result.data["zasoby"]}


def test_stock_with_consumption_gives_clock_range(empty_store):
    ev = zapas(empty_store, "wodociag", {"zasob": "Z1", "ilosc": 600.0, "jm": "m3", "zuzycie_na_h": 100.0, "krytyczny": True})

    z1 = by_key(forecast_stock(empty_store, now=NOW))[("wodociag", "Z1")]

    # 600 / 100 = 6 h od pomiaru 07:00, zakres przy ±20% spalania: 5 h – 7.5 h
    assert z1["godziny"] == 6.0 and (z1["godziny_min"], z1["godziny_max"]) == (5.0, 7.5)
    assert z1["termin_min"] == (NOW + timedelta(hours=4)).isoformat()
    assert z1["termin_max"] == (NOW + timedelta(hours=6.5)).isoformat()
    assert z1["pozostalo_teraz"] == 500.0 and z1["policzone"] is True
    assert z1["zrodla"] == [ev.id]


def test_summary_speaks_clock_time_and_cites(empty_store):
    ev = zapas(empty_store, "wodociag", {"zasob": "Z1", "ilosc": 600.0, "jm": "m3", "zuzycie_na_h": 100.0})

    summary = forecast_stock(empty_store, now=NOW).summary

    lo, hi = (NOW + timedelta(hours=4)).astimezone(), (NOW + timedelta(hours=6.5)).astimezone()
    assert "Z1 (wodociag): pusty między " in summary
    assert f"{lo:%H:%M} a " in summary and f"{hi:%H:%M} (5–7.5 h od pomiaru, teraz ok. 500 m3)" in summary
    assert f"[ev:{ev.id[:8]}]" in summary


def test_reported_autonomy_is_shown_as_reported_not_computed(empty_store):
    zapas(empty_store, "apteka-lipowa", {"zasob": "chlod", "autonomia_h": 4.0, "krytyczny": True})

    result = forecast_stock(empty_store, now=NOW)
    chlod = by_key(result)[("apteka-lipowa", "chlod")]

    assert chlod["policzone"] is False and "pozostalo_teraz" not in chlod
    assert chlod["termin_min"] == chlod["termin_max"] == (NOW + timedelta(hours=3)).isoformat()
    assert "zgłoszone, nie policzone" in result.summary


def test_missing_data_is_question_mark_not_zero(empty_store):
    zapas(empty_store, "sklep-rynek", {"zasob": "woda", "ilosc": 2400.0, "jm": "l"})

    result = forecast_stock(empty_store, now=NOW)
    woda = by_key(result)[("sklep-rynek", "woda")]

    assert woda["termin_min"] is None and woda["termin_max"] is None
    assert "woda (sklep-rynek): ?" in result.summary


def test_latest_record_per_node_and_resource_wins(empty_store):
    zapas(empty_store, "wodociag", {"zasob": "Z1", "ilosc": 900.0, "zuzycie_na_h": 100.0}, measured=NOW - timedelta(hours=3))
    zapas(empty_store, "wodociag", {"zasob": "Z1", "ilosc": 600.0, "zuzycie_na_h": 100.0})

    assert len(forecast_stock(empty_store, now=NOW).data["zasoby"]) == 1
    assert by_key(forecast_stock(empty_store, now=NOW))[("wodociag", "Z1")]["godziny"] == 6.0


def test_event_from_the_future_is_skipped_with_warning(empty_store):
    zapas(empty_store, "wodociag", {"zasob": "Z1", "ilosc": 600.0, "zuzycie_na_h": 100.0})
    ev = zapas(empty_store, "wodociag", {"zasob": "Z1", "ilosc": 9000.0, "zuzycie_na_h": 1.0},
               measured=None, ts=datetime.now(UTC) + timedelta(days=365))

    result = forecast_stock(empty_store, now=NOW)

    assert by_key(result)[("wodociag", "Z1")]["godziny"] == 6.0
    assert any("przyszłości" in w and ev.id[:8] in w for w in result.data["warnings"])


def test_critical_generators_from_mvp_are_included_unchanged(store):
    result = forecast_stock(store, now=NOW)

    gens = {r["zasob"]: r["godziny"] for r in result.data["zasoby"] if r["rodzaj"] == "agregat"}
    assert gens == {"paliwo AGR-P3": 3.75, "paliwo AGR-SZTAB": 5.0, "paliwo AGR-DPS": 6.0}


def test_sorted_by_earliest_deadline_unknown_last(empty_store):
    zapas(empty_store, "sklep-rynek", {"zasob": "woda", "ilosc": 2400.0})
    zapas(empty_store, "wodociag", {"zasob": "Z1", "ilosc": 600.0, "zuzycie_na_h": 100.0})
    zapas(empty_store, "apteka-lipowa", {"zasob": "chlod", "autonomia_h": 2.0})

    order = [r["zasob"] for r in forecast_stock(empty_store, now=NOW).data["zasoby"]]
    assert order == ["chlod", "Z1", "woda"]


def test_stock_deadlines_earliest_critical_per_node(store):
    zapas(store, "wodociag", {"zasob": "Z2", "ilosc": 500.0, "zuzycie_na_h": 100.0, "krytyczny": True})
    zapas(store, "wodociag", {"zasob": "chlor", "ilosc": 1.0, "zuzycie_na_h": 1.0, "krytyczny": False})

    deadlines = stock_deadlines(store, now=NOW)

    # wodociąg: Z2 pusty od 07:00 + 4.1 h, a AGR-P3 (węzeł wodociag) wcześniej; chlor nie jest krytyczny
    assert deadlines["wodociag"]["zasob"] in {"Z2", "paliwo AGR-P3"}
    assert deadlines["wodociag"]["zasob"] != "chlor"
    assert set(deadlines) >= {"wodociag", "gmina", "dps-lesna"}
    assert deadlines["wodociag"]["termin_min"] <= deadlines["wodociag"]["termin_max"]
    assert deadlines["wodociag"]["zrodla"]
