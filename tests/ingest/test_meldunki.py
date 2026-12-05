"""Meldunki służb: import arkusza `Meldunki` i łączenie kanałów na mini-arkuszach w tmp_path."""

from __future__ import annotations

from openpyxl import Workbook

from golab.ingest.meldunki import ingest_meldunki, merge_reports
from golab.schemas import EventType, Source

COLUMNS = ["czas_pomiaru", "jednostka", "typ", "kanal", "przekazal", "pole", "wartosc", "jm"]
T = "2026-12-05 07:30"


def _write(path, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Meldunki"
    ws.append(COLUMNS)
    for row in rows:
        ws.append(list(row))
    wb.save(path)
    return path


def test_wszystkie_typy_daja_zdarzenia_z_wlasciwym_typem(store, tmp_path):
    path = _write(
        tmp_path / "meldunki.xlsx",
        [
            (T, "Szpital", "stan_szpitala", "radio", "Dyżurny", "agregat_dziala", "TAK", ""),
            (T, "OSP Nowa", "zasoby_sluzby", "telefon", "", "paliwo_l", 120, "l"),
            (T, "Droga 7", "droga", "patrol", "", "d-12", "zablokowana", ""),
            (T, "Kurier 1", "kurier", "pakiet", "", "wyjazd", "2026-12-05 08:00", ""),
        ],
    )

    result = ingest_meldunki(store, path, root=tmp_path)

    by = {(e.subject, e.value["pole"]): e for e in store.all()}
    assert by[("stan_szpitala", "agregat_dziala")].type == EventType.status
    assert by[("kurier", "wyjazd")].type == EventType.resource
    assert by[("kurier", "wyjazd")].value["wartosc"].startswith("2026-12-05T08:00")
    assert by[("zasoby_sluzby", "paliwo_l")].value["wartosc"] == 120.0
    assert by[("stan_szpitala", "agregat_dziala")].value["wartosc"] is True
    assert by[("droga", "D-12")].value["wartosc"] == "zablokowana"
    assert by[("zasoby_sluzby", "paliwo_l")].value["wiarygodnosc"] == "srednia"
    assert by[("droga", "D-12")].value["wiarygodnosc"] == "wysoka"
    assert all(e.source.file == "meldunki.xlsx" for e in store.all())
    assert by[("stan_szpitala", "agregat_dziala")].source.locator == "Meldunki!A2:H2"
    assert len(result.event_ids) == 4


def test_pole_i_typ_spoza_listy_odrzucone(store, tmp_path):
    path = _write(
        tmp_path / "m.xlsx",
        [
            (T, "Szpital", "stan_szpitala", "radio", "", "nazwisko_pacjenta", "Kowalski", ""),
            (T, "Szpital", "pacjenci", "radio", "", "wolne_lozka", 3, ""),
        ],
    )

    result = ingest_meldunki(store, path, root=tmp_path)

    assert store.all() == []
    assert result.event_ids == []
    text = " ".join(result.data["warnings"])
    assert text.count("spoza listy") == 2 and "nazwisko_pacjenta" in text


def test_pusta_wartosc_daje_zdarzenie_bez_wartosci(store, tmp_path):
    path = _write(tmp_path / "m.xlsx", [(T, "Szpital", "stan_szpitala", "radio", "", "wolne_lozka", None, "")])

    result = ingest_meldunki(store, path, root=tmp_path)

    (ev,) = store.all()
    assert "wartosc" not in ev.value
    assert any("brak wartości" in w for w in result.data["warnings"])
    (fakt,) = merge_reports(store).data["fakty"]
    assert fakt["wartosc"] == "?" and fakt["status"] == "brak wartości"


def test_zgodne_kanaly_potwierdzaja_fakt(store, tmp_path):
    path = _write(
        tmp_path / "m.xlsx",
        [
            (T, "Zakład", "zasoby_sluzby", "radio", "", "paliwo_l", 300, "l"),
            (T, "Zakład", "zasoby_sluzby", "pakiet", "", "paliwo_l", 300, "l"),
        ],
    )
    ingest_meldunki(store, path, root=tmp_path)

    (fakt,) = merge_reports(store).data["fakty"]

    assert fakt["status"] == "potwierdzone 2 kanałami" and fakt["wartosc"] == 300.0
    assert fakt["ostrzezenie"] is None


def test_sprzeczne_kanaly_daja_wariant_pesymistyczny_z_zrodlami(store, tmp_path):
    path = _write(
        tmp_path / "m.xlsx",
        [
            (T, "Zakład", "zasoby_sluzby", "radio", "", "paliwo_l", 300, "l"),
            (T, "Zakład", "zasoby_sluzby", "telefon", "", "paliwo_l", 200, "l"),
            (T, "Szpital", "stan_szpitala", "radio", "", "agregat_dziala", "TAK", ""),
            (T, "Szpital", "stan_szpitala", "telefon", "", "agregat_dziala", "NIE", ""),
            (T, "Droga 7", "droga", "radio", "", "D-12", "przejezdna", ""),
            (T, "Droga 7", "droga", "patrol", "", "D-12", "zablokowana", ""),
        ],
    )
    ingest_meldunki(store, path, root=tmp_path)

    fakty = {(f["subject"], f["pole"]): f for f in merge_reports(store).data["fakty"]}

    paliwo = fakty[("zasoby_sluzby", "paliwo_l")]
    assert paliwo["status"] == "sprzeczne" and paliwo["wartosc"] == 200.0
    assert "300" in paliwo["ostrzezenie"] and "200" in paliwo["ostrzezenie"] and "[ev:" in paliwo["ostrzezenie"]
    assert fakty[("stan_szpitala", "agregat_dziala")]["wartosc"] is False
    assert fakty[("droga", "D-12")]["wartosc"] == "zablokowana"


def test_meldunek_starszy_niz_godzina_nie_jest_sprzecznoscia(store, tmp_path):
    path = _write(
        tmp_path / "m.xlsx",
        [
            ("2026-12-05 07:00", "Zakład", "zasoby_sluzby", "radio", "", "paliwo_l", 300, "l"),
            ("2026-12-05 08:30", "Zakład", "zasoby_sluzby", "telefon", "", "paliwo_l", 200, "l"),
        ],
    )
    ingest_meldunki(store, path, root=tmp_path)

    (fakt,) = merge_reports(store).data["fakty"]

    assert fakt["status"] == "jeden kanał" and fakt["wartosc"] == 200.0
    assert fakt["ostrzezenie"] is None


def test_ponowny_import_nie_dubluje_zdarzen(store, tmp_path):
    path = _write(
        tmp_path / "m.xlsx",
        [
            (T, "Szpital", "stan_szpitala", "radio", "", "wolne_lozka", 5, ""),
            (T, "Droga 7", "droga", "patrol", "", "D-12", "przejezdna", ""),
        ],
    )

    first = ingest_meldunki(store, path, root=tmp_path).event_ids
    second = ingest_meldunki(store, path, root=tmp_path).event_ids

    assert first == second and len(store.all()) == 2


def test_merge_ignoruje_zdarzenia_innego_autora(store, tmp_path):
    path = _write(tmp_path / "m.xlsx", [(T, "Droga 7", "droga", "radio", "", "D-12", "przejezdna", "")])
    ingest_meldunki(store, path, root=tmp_path)
    store.new_event(
        EventType.status,
        "droga",
        {"jednostka": "Droga 7", "typ": "droga", "pole": "D-12", "wartosc": "zablokowana", "kanal": "patrol"},
        Source(file="drogi.xlsx", locator="Drogi!A2:C2"),
        "ingest_source",
    )

    (fakt,) = merge_reports(store).data["fakty"]

    assert fakt["wartosc"] == "przejezdna" and fakt["status"] == "jeden kanał"


def test_nieznany_kanal_jest_niska_wiarygodnoscia_z_ostrzezeniem(store, tmp_path):
    path = _write(tmp_path / "m.xlsx", [(T, "Szpital", "stan_szpitala", "plotka", "", "wolne_lozka", 5, "")])

    result = ingest_meldunki(store, path, root=tmp_path)

    (ev,) = store.all()
    assert ev.value["wiarygodnosc"] == "niska"
    assert any("nieznany" in w for w in result.data["warnings"])
    assert result.event_ids == [ev.id]
