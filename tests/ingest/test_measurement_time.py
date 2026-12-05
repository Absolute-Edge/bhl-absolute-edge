"""Czas pomiaru w arkuszach (#58 B7): opcjonalna kolumna/pole `czas_pomiaru`, bez niego nie ma ostrzeżeń przy imporcie."""

from datetime import datetime

from excel_builders import GENERATOR_HEADER, GENERATOR_ROWS, STATION_ROWS, write_generators_xlsx, write_station_xlsx
from openpyxl import Workbook

from golab.ingest.excel import ingest_source

SIX_AM = datetime(2026, 12, 5, 6, 0)


def generators_with_time(path, times):
    wb = Workbook()
    ws = wb.active
    ws.title = "Agregaty"
    ws.append([*GENERATOR_HEADER, "Czas pomiaru"])
    for row, t in zip(GENERATOR_ROWS, times):
        ws.append([*row, t])
    wb.save(path)
    return path


def values(store, subject):
    return {e.value.get("id", e.node): e.value for e in store.all(subject=subject)}


def test_generator_measurement_time_from_date_cell(store, tmp_path):
    ingest_source(store, generators_with_time(tmp_path / "a.xlsx", [SIX_AM] * 4))

    assert values(store, "agregat")["AGR-P3"]["czas_pomiaru"] == SIX_AM.astimezone().isoformat()


def test_generator_measurement_time_from_text(store, tmp_path):
    ingest_source(store, generators_with_time(tmp_path / "a.xlsx", ["2026-12-05 06:00"] * 4))

    assert values(store, "agregat")["AGR-DPS"]["czas_pomiaru"] == SIX_AM.astimezone().isoformat()


def test_unreadable_measurement_time_is_skipped_with_warning(store, tmp_path):
    result = ingest_source(store, generators_with_time(tmp_path / "a.xlsx", ["rano", SIX_AM, SIX_AM, SIX_AM]))

    p3 = values(store, "agregat")["AGR-P3"]
    assert "czas_pomiaru" not in p3
    assert p3["paliwo_litry"] == 30.0
    assert any("AGR-P3.czas_pomiaru" in w for w in result.data["warnings"])


def test_sheet_without_measurement_time_gives_no_extra_warning(store, tmp_path):
    result = ingest_source(store, write_generators_xlsx(tmp_path / "a.xlsx"))

    assert not any("czas_pomiaru" in w for w in result.data["warnings"])
    assert "czas_pomiaru" not in values(store, "agregat")["AGR-P3"]


def test_station_measurement_time_row(store, tmp_path):
    rows = [*STATION_ROWS, ("czas_pomiaru", SIX_AM, "")]
    ingest_source(store, write_station_xlsx(tmp_path / "s.xlsx", rows))

    (station,) = store.all(subject="stan_stacji")
    assert station.value["czas_pomiaru"] == SIX_AM.astimezone().isoformat()
    assert station.value["paliwo_on_litry"] == 8000.0


def test_generator_owner_is_optional_text_column(store, tmp_path):
    """v2 (§3.2): `wlasciciel` agregatu jest opcjonalny; arkusz MVP bez tej kolumny nie dostaje ostrzeżeń."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Agregaty"
    ws.append([*GENERATOR_HEADER, "wlasciciel"])
    ws.append([*GENERATOR_ROWS[0], "  OSP Leśna "])
    ws.append([*GENERATOR_ROWS[1], None])
    wb.save(tmp_path / "a.xlsx")

    result = ingest_source(store, tmp_path / "a.xlsx")

    by_id = values(store, "agregat")
    first, second = GENERATOR_ROWS[0][0], GENERATOR_ROWS[1][0]
    assert by_id[first]["wlasciciel"] == "OSP Leśna"
    assert "wlasciciel" not in by_id[second]
    assert not any("wlasciciel" in w for w in result.data["warnings"])
