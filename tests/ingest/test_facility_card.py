"""#93: karta placówki (Stany, Zapasy, Oferta, Potrzeby, Pojazdy) i rejestr gminy (placówki, zależności, drogi)."""

from __future__ import annotations

from datetime import datetime

import pytest
from openpyxl import Workbook

from golab.events.store import EventStore
from golab.ingest.excel import ingest_source

SIX = datetime(2026, 12, 6, 6, 0)


def xlsx(path, sheets: dict[str, list[list]]):
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for row in rows:
            ws.append(row)
    wb.save(path)
    return path


@pytest.fixture
def apteka(tmp_path):
    s = EventStore(tmp_path / "apteka.db", node="apteka-lipowa")
    yield s
    s.close()


def values(store, subject):
    return [e.value for e in store.all(subject=subject)]


CARD = {
    "Stany": [
        ["pole", "wartosc", "jednostka", "czas_pomiaru"],
        ["prad_z_sieci", "NIE", "", SIX],
        ["lodowka_dziala", "NIE", "", SIX],
        ["temperatura_lodowki_c", 6.5, "°C", SIX],
    ],
    "Zapasy": [
        ["zasob", "ilosc", "jm", "zuzycie_na_h", "autonomia_h", "krytyczny", "czas_pomiaru"],
        ["chlod", None, "", None, 4, "TAK", SIX],
        ["insulina", 60, "op.", None, None, "TAK", SIX],
    ],
    "Oferta": [
        ["zasob", "stan", "rezerwa_wlasna", "zobowiazania", "jm", "moc_kw", "dostepne_od", "dostepne_do", "warunki"],
        ["insulina", 60, 10, 0, "op.", None, SIX, datetime(2026, 12, 6, 16, 0), "odbiór własny"],
    ],
    "Potrzeby": [
        ["kategoria", "ilosc", "jm", "moc_kw_min", "termin", "uzasadnienie"],
        ["prad", None, "", 1, datetime(2026, 12, 6, 12, 0), "lodówka z insuliną"],
    ],
    "Pojazdy": [
        ["id", "rodzaj", "ladownosc", "jm", "dostepny_od", "dostepny_do", "baza"],
        ["BUS-1", "bus", 800, "kg", SIX, None, "apteka-lipowa"],
    ],
}


def test_card_sheets_become_events_with_sheet_and_row(apteka, tmp_path):
    result = ingest_source(apteka, xlsx(tmp_path / "apteka.xlsx", CARD))

    subjects = sorted(e["subject"] for e in result.data["events"])
    assert subjects == ["oferta", "pojazd", "potrzeba", "stan_placowki", "zapas", "zapas"]
    (oferta,) = apteka.all(subject="oferta")
    assert oferta.type == "offer"
    assert oferta.source.file.endswith("apteka.xlsx") and oferta.source.locator == "Oferta!A2:I2"
    assert apteka.all(subject="potrzeba")[0].type == "need"
    assert apteka.all(subject="pojazd")[0].type == "resource"


def test_facility_state_is_generalised_station_format(apteka, tmp_path):
    ingest_source(apteka, xlsx(tmp_path / "apteka.xlsx", {"Stany": CARD["Stany"]}))

    (state,) = values(apteka, "stan_placowki")
    assert state["prad_z_sieci"] is False and state["temperatura_lodowki_c"] == 6.5
    assert state["czas_pomiaru"] == SIX.astimezone().isoformat()
    assert apteka.all(subject="stan_stacji") == []


def test_station_still_gives_stan_stacji(tmp_path):
    s = EventStore(tmp_path / "s.db", node="stacja-orlik")
    ingest_source(s, xlsx(tmp_path / "stany.xlsx", {"Stany": [["pole", "wartosc"], ["paliwo_on_litry", 8000]]}))

    assert values(s, "stan_stacji") == [{"paliwo_on_litry": 8000.0}]
    s.close()


def test_empty_cell_is_missing_key_never_zero(apteka, tmp_path):
    ingest_source(apteka, xlsx(tmp_path / "apteka.xlsx", {"Zapasy": CARD["Zapasy"]}))

    chlod = next(v for v in values(apteka, "zapas") if v["zasob"] == "chlod")
    assert chlod == {"zasob": "chlod", "autonomia_h": 4.0, "krytyczny": True, "czas_pomiaru": SIX.astimezone().isoformat()}


def test_typed_values(apteka, tmp_path):
    ingest_source(apteka, xlsx(tmp_path / "apteka.xlsx", CARD))

    (oferta,) = values(apteka, "oferta")
    assert oferta["stan"] == 60.0 and oferta["warunki"] == "odbiór własny"
    assert oferta["dostepne_do"] == datetime(2026, 12, 6, 16, 0).astimezone().isoformat()
    (potrzeba,) = values(apteka, "potrzeba")
    assert potrzeba["moc_kw_min"] == 1.0 and "ilosc" not in potrzeba


def test_row_without_key_column_is_skipped_with_warning(apteka, tmp_path):
    rows = [CARD["Zapasy"][0], [None, 10, "l", 1, None, "NIE", SIX]]
    result = ingest_source(apteka, xlsx(tmp_path / "apteka.xlsx", {"Zapasy": rows}))

    assert apteka.all(subject="zapas") == []
    assert any("Zapasy!A2" in w and "zasob" in w for w in result.data["warnings"])


def test_unreadable_cell_is_skipped_with_warning(apteka, tmp_path):
    rows = [CARD["Zapasy"][0], ["woda", "dużo", "l", 1, None, "NIE", SIX]]
    result = ingest_source(apteka, xlsx(tmp_path / "apteka.xlsx", {"Zapasy": rows}))

    (zapas,) = values(apteka, "zapas")
    assert "ilosc" not in zapas
    assert any("woda.ilosc" in w for w in result.data["warnings"])


def test_field_outside_profile_whitelist_is_flagged(apteka, tmp_path):
    rows = [["pole", "wartosc"], ["lodowka_dzila", "TAK"], ["lodowka_dziala", "TAK"]]
    result = ingest_source(apteka, xlsx(tmp_path / "apteka.xlsx", {"Stany": rows}))

    assert values(apteka, "stan_placowki")[0]["lodowka_dzila"] is True  # zostaje lokalnie
    flagged = [w for w in result.data["warnings"] if "białej listy" in w]
    assert len(flagged) == 1 and "lodowka_dzila" in flagged[0]


def test_forbidden_field_stays_local_without_warning(apteka, tmp_path):
    """Rezerwa i zobowiązania są w `never` profilu: zostają w placówce (oferta liczy się z nich), bez alarmu."""
    result = ingest_source(apteka, xlsx(tmp_path / "apteka.xlsx", {"Oferta": CARD["Oferta"]}))

    assert not any("białej listy" in w for w in result.data["warnings"])


REGISTRY = {
    "Placowki": [
        ["id", "nazwa", "typ", "x", "y", "klasa", "ludzie", "ludzie_lezacy", "oczekiwany_meldunek_h", "kanal_kontaktu"],
        ["dps-lesna", "DPS Leśna", "dps", 40, 70, "A", 38, 4, 4, "radio"],
        ["sklep-rynek", "Sklep przy rynku", "sklep", 60, 20, "C", None, None, 12, "patrol"],
    ],
    "Zaleznosci": [
        ["od", "do", "rodzaj", "bufor_h", "opis"],
        ["SUW-1", "Z1", "woda", 6, "zbiornik Z1"],
    ],
    "Drogi": [
        ["od", "do", "odcinek", "czas_min", "stan", "czas_pomiaru", "zrodlo"],
        ["W3", "W7", "D-12", 12, "zablokowana", datetime(2026, 12, 6, 7, 50), "KPP"],
    ],
}


def test_registry_sheets_on_gmina(store, tmp_path):
    ingest_source(store, xlsx(tmp_path / "rejestr.xlsx", REGISTRY))

    dps, sklep = sorted(values(store, "placowka_rejestr"), key=lambda v: v["id"])
    assert dps == {"id": "dps-lesna", "nazwa": "DPS Leśna", "typ": "dps", "x": 40.0, "y": 70.0, "klasa": "A",
                   "ludzie": 38.0, "ludzie_lezacy": 4.0, "oczekiwany_meldunek_h": 4.0, "kanal_kontaktu": "radio"}
    assert "ludzie" not in sklep
    assert values(store, "zaleznosc") == [{"od": "SUW-1", "do": "Z1", "rodzaj": "woda", "bufor_h": 6.0, "opis": "zbiornik Z1"}]
    (droga,) = store.all(subject="droga")
    assert droga.value["stan"] == "zablokowana" and droga.value["czas_min"] == 12.0
    assert droga.source.locator == "Drogi!A2:G2"


def test_registry_is_read_only_on_gmina(apteka, tmp_path):
    result = ingest_source(apteka, xlsx(tmp_path / "rejestr.xlsx", REGISTRY))

    assert apteka.all(subject="placowka_rejestr") == []
    assert any("Placowki" in w and "gmin" in w for w in result.data["warnings"])


def test_bad_header_is_not_recognised(apteka, tmp_path):
    result = ingest_source(apteka, xlsx(tmp_path / "x.xlsx", {"Zapasy": [["co", "ile"], ["woda", 5]]}))

    assert result.event_ids == []
    assert "Nie rozpoznano" in result.summary


def test_mvp_files_unchanged(store, station_xlsx, generators_xlsx):
    station = ingest_source(store, station_xlsx)
    gens = ingest_source(store, generators_xlsx)

    assert [e["subject"] for e in station.data["events"]] == ["stan_stacji"]
    assert [e["subject"] for e in gens.data["events"]] == ["agregat"] * 4


def test_ingest_source_recognises_service_reports_sheet(store, tmp_path):
    """Arkusz Meldunki (#97) idzie przez to samo narzędzie co karty: parser wybierany po nagłówkach."""
    from openpyxl import Workbook

    from golab.ingest.excel import ingest_source

    wb = Workbook()
    ws = wb.active
    ws.title = "Meldunki"
    ws.append(["czas_pomiaru", "jednostka", "typ", "kanal", "pole", "wartosc"])
    ws.append(["2026-12-05 07:30", "Szpital", "stan_szpitala", "radio", "paliwo_l", 300])
    ws.append(["2026-12-05 07:30", "Droga 7", "droga", "patrol", "D-12", "zablokowana"])
    ws.append(["2026-12-05 07:30", "Nikt", "plotka", "radio", "x", 1])
    wb.save(tmp_path / "meldunki.xlsx")

    result = ingest_source(store, tmp_path / "meldunki.xlsx", root=tmp_path)

    assert sorted(e.subject for e in store.all()) == ["droga", "stan_szpitala"]
    assert all(e.author == "ingest_meldunki" for e in store.all())
    assert "Meldunki!A4" in result.summary and "spoza listy" in result.summary


SERVICES = {
    "Sluzby": [
        ["id", "nazwa", "rodzaj", "baza", "kanal_kontaktu"],
        ["kpp", "Policja, KPP", "policja", "W2", "radio"],
        ["wot", "Wojsko, pododdział WOT", "Wojsko", "W5", "radio"],
        ["xyz", "Nieznana", "ochrona", "W1", "telefon"],
    ],
}


def test_services_registry_on_gmina(store, tmp_path):
    """#189: sluzby.xlsx → status/sluzba_rejestr na wiersz, ze źródłem; rodzaj z zamkniętej listy."""
    result = ingest_source(store, xlsx(tmp_path / "sluzby.xlsx", SERVICES))

    rows = {e.value["id"]: e for e in store.all(subject="sluzba_rejestr")}
    assert rows["kpp"].value == {"id": "kpp", "nazwa": "Policja, KPP", "rodzaj": "policja", "baza": "W2",
                                 "kanal_kontaktu": "radio"}
    assert rows["kpp"].source.locator == "Sluzby!A2:E2"
    assert rows["wot"].value["rodzaj"] == "wojsko"
    assert "xyz" not in rows
    assert any("Sluzby!A4" in w and "ochrona" in w for w in result.data["warnings"])


def test_services_registry_is_read_only_on_gmina(apteka, tmp_path):
    ingest_source(apteka, xlsx(tmp_path / "sluzby.xlsx", SERVICES))

    assert apteka.all(subject="sluzba_rejestr") == []


def test_vehicles_sheet_is_not_taken_for_services(store, tmp_path):
    ingest_source(store, xlsx(tmp_path / "karta.xlsx", {"Pojazdy": CARD["Pojazdy"]}))

    assert store.all(subject="sluzba_rejestr") == [] and len(store.all(subject="pojazd")) == 1
