import json

from excel_builders import GENERATOR_ROWS, STATION_ROWS, write_generators_xlsx, write_station_xlsx

from golab.ingest.excel import ingest_generators_excel, ingest_source, ingest_station_excel
from golab.schemas import EventType, ToolResult


def test_station_excel_gives_one_status_event_with_typed_values(store, station_xlsx):
    events = ingest_station_excel(store, station_xlsx)

    assert len(events) == 1
    ev = events[0]
    assert ev.type == EventType.status
    assert ev.subject == "stan_stacji"
    assert ev.value == {
        "paliwo_on_litry": 8000.0,
        "paliwo_pb_litry": 5000.0,
        "dystrybutor_dziala": False,
        "terminal_platniczy_dziala": False,
        "przylacze_agregatu": True,
        "moc_przylacza_kw": 20.0,
        "cena_on": 6.89,
        "obroty_dzien": 48210.0,
    }
    assert ev.source.locator == "Stany!A2:C9"
    assert ev.source.file.endswith("stany.xlsx")


def test_generators_excel_gives_one_event_per_row_with_row_locator(store, generators_xlsx):
    events = ingest_generators_excel(store, generators_xlsx)

    assert [e.value["id"] for e in events] == ["AGR-P3", "AGR-SZTAB", "AGR-DPS", "AGR-ZK"]
    assert all(e.type == EventType.status and e.subject == "agregat" for e in events)
    assert [e.source.locator for e in events] == ["Agregaty!A2:I2", "Agregaty!A3:I3", "Agregaty!A4:I4", "Agregaty!A5:I5"]
    assert events[0].value == {
        "id": "AGR-P3",
        "obiekt": "Pompownia P3",
        "node": "wodociag",
        "moc_kw": 25.0,
        "paliwo_litry": 30.0,
        "pojemnosc_zbiornika_l": 120.0,
        "spalanie_l_h": 8.0,
        "krytyczny": True,
        "mobilny": False,
    }
    assert events[3].value["mobilny"] is True and events[3].value["krytyczny"] is False


def test_reingest_does_not_duplicate_events(store, station_xlsx, generators_xlsx):
    first = ingest_station_excel(store, station_xlsx) + ingest_generators_excel(store, generators_xlsx)
    second = ingest_station_excel(store, station_xlsx) + ingest_generators_excel(store, generators_xlsx)

    assert [e.id for e in first] == [e.id for e in second]
    assert len(store.all()) == 5


def test_source_file_is_relative_to_cwd_when_possible(store, station_xlsx, monkeypatch):
    monkeypatch.chdir(station_xlsx.parent)
    (ev,) = ingest_station_excel(store, station_xlsx)
    assert ev.source.file == "stany.xlsx"


def test_ingest_source_picks_parser_by_headers_not_file_name(store, tmp_path):
    station = write_station_xlsx(tmp_path / "plik1.xlsx")
    gens = write_generators_xlsx(tmp_path / "stany.xlsx")  # myląca nazwa

    r1 = ingest_source(store, station)
    r2 = ingest_source(store, gens)

    assert isinstance(r1, ToolResult) and isinstance(r2, ToolResult)
    assert [store.get(i).subject for i in r1.event_ids] == ["stan_stacji"]
    assert [store.get(i).subject for i in r2.event_ids] == ["agregat"] * 4


def test_clients_sheet_is_never_read(store, station_xlsx):
    result = ingest_source(store, station_xlsx)

    dump = json.dumps([e.model_dump(mode="json") for e in store.all()], ensure_ascii=False)
    assert "Przynęta" not in dump and "5260000000" not in dump
    assert "Klienci" not in dump
    assert "Klienci" in result.summary  # operator widzi, że arkusz pominięto


def test_missing_cell_is_skipped_with_warning_never_zero(store, tmp_path):
    rows = [r if r[0] != "moc_przylacza_kw" else ("moc_przylacza_kw", None, "kW") for r in STATION_ROWS]
    path = write_station_xlsx(tmp_path / "stany.xlsx", rows=rows)

    result = ingest_source(store, path)

    (ev,) = store.all()
    assert "moc_przylacza_kw" not in ev.value
    assert "moc_przylacza_kw" in result.summary
    assert result.data["warnings"]


def test_unreadable_value_is_skipped_with_warning(store, tmp_path):
    rows = [list(r) for r in GENERATOR_ROWS]
    rows[0][6] = "dużo"  # spalanie_l_h AGR-P3
    path = write_generators_xlsx(tmp_path / "agregaty.xlsx", rows=rows)

    result = ingest_source(store, path)

    p3 = next(e for e in store.all() if e.value["id"] == "AGR-P3")
    assert "spalanie_l_h" not in p3.value
    assert "AGR-P3" in result.summary and "spalanie_l_h" in result.summary


def test_generator_row_without_id_is_skipped_with_warning(store, tmp_path):
    rows = [list(r) for r in GENERATOR_ROWS]
    rows[1][0] = None
    path = write_generators_xlsx(tmp_path / "agregaty.xlsx", rows=rows)

    result = ingest_source(store, path)

    assert [e.value["id"] for e in store.all()] == ["AGR-P3", "AGR-DPS", "AGR-ZK"]
    assert "Agregaty!A3:I3" in result.summary


def test_number_strings_with_comma_and_lowercase_bools_are_parsed(store, tmp_path):
    rows = [("paliwo_on_litry", "8 000,5", "l"), ("dystrybutor_dziala", "nie", ""), ("przylacze_agregatu", True, "")]
    path = write_station_xlsx(tmp_path / "stany.xlsx", rows=rows, with_clients=False)

    (ev,) = ingest_station_excel(store, path)

    assert ev.value == {"paliwo_on_litry": 8000.5, "dystrybutor_dziala": False, "przylacze_agregatu": True}


def test_unknown_workbook_returns_result_with_warning(store, tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["coś", "innego"])
    path = tmp_path / "inne.xlsx"
    wb.save(path)

    result = ingest_source(store, path)

    assert result.event_ids == []
    assert "nie rozpoznano" in result.summary.lower()


def test_tool_result_lists_every_event_with_source(store, station_xlsx, generators_xlsx):
    result = ingest_source(store, generators_xlsx)

    assert len(result.event_ids) == 4
    for item in result.data["events"]:
        assert item["file"].endswith("agregaty.xlsx") and item["locator"].startswith("Agregaty!")


def test_generators_sheet_without_optional_column_is_still_recognized(store, tmp_path):
    from openpyxl import Workbook

    from excel_builders import GENERATOR_HEADER

    wb = Workbook()
    ws = wb.active
    ws.title = "Agregaty"
    ws.append([h for h in GENERATOR_HEADER if h != "node"])
    for row in GENERATOR_ROWS:
        ws.append([v for h, v in zip(GENERATOR_HEADER, row) if h != "node"])
    path = tmp_path / "agregaty.xlsx"
    wb.save(path)

    result = ingest_source(store, path)

    assert len(result.event_ids) == 4
    assert all("node" not in store.get(i).value for i in result.event_ids)
    assert store.get(result.event_ids[0]).source.locator == "Agregaty!A2:H2"
    assert "node" in result.summary
