"""Źródła względne (#59 B3): w zdarzeniu (a więc w pakiecie) nigdy nie ma /home/… ani C:/Users/…."""

from excel_builders import write_station_xlsx

from golab.events.store import EventStore
from golab.ingest.excel import ingest_source


def repo_with_station(tmp_path):
    root = tmp_path / "repo"
    (root / "data" / "stacja_orlik").mkdir(parents=True)
    return root, write_station_xlsx(root / "data" / "stacja_orlik" / "stany.xlsx")


def test_source_is_relative_to_given_root_not_cwd(store, tmp_path, monkeypatch):
    root, xlsx = repo_with_station(tmp_path)
    (tmp_path / "gdzies").mkdir()
    monkeypatch.chdir(tmp_path / "gdzies")

    result = ingest_source(store, xlsx, root=root)

    assert result.data["file"] == "data/stacja_orlik/stany.xlsx"
    assert store.get(result.event_ids[0]).source.file == "data/stacja_orlik/stany.xlsx"


def test_file_outside_root_is_stored_as_bare_name(store, tmp_path, monkeypatch):
    root, _ = repo_with_station(tmp_path)
    outside = write_station_xlsx(tmp_path / "Pulpit-stany.xlsx")
    monkeypatch.chdir(root)

    result = ingest_source(store, outside)

    file = store.get(result.event_ids[0]).source.file
    assert file == "Pulpit-stany.xlsx"
    assert str(tmp_path) not in result.summary


def test_cli_and_session_root_give_the_same_event_id(tmp_path, monkeypatch):
    """CLI odpala się z repo, Air z katalogu sesji: ten sam plik ma dać to samo zdarzenie, bez dubli po imporcie."""
    root, xlsx = repo_with_station(tmp_path)
    cli, acp = EventStore(tmp_path / "cli.db", "gmina"), EventStore(tmp_path / "acp.db", "gmina")

    monkeypatch.chdir(root)
    from_cli = ingest_source(cli, "data/stacja_orlik/stany.xlsx").event_ids
    monkeypatch.chdir(tmp_path)
    from_acp = ingest_source(acp, xlsx, root=root).event_ids

    assert from_cli == from_acp
    cli.close()
    acp.close()


def test_photo_source_is_relative_to_root(store, tmp_path, monkeypatch, generators_xlsx):
    root = tmp_path / "repo"
    photo = root / "data" / "dps" / "kartka1.jpg"
    photo.parent.mkdir(parents=True)
    photo.write_bytes(b"jpg")
    ingest_source(store, generators_xlsx)
    monkeypatch.chdir(tmp_path)

    def reader(_):
        return {"agregat_id": "AGR-DPS", "wiersze": [{"data": "2026-12-05", "godzina": "06:00", "paliwo_litry": 18.0, "pewnosc": 0.9}]}

    result = ingest_source(store, photo, reader=reader, root=root)

    assert store.get(result.event_ids[0]).source.file == "data/dps/kartka1.jpg"


def test_photo_without_reader_reports_relative_path(store, tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "data").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)

    result = ingest_source(store, root / "data" / "kartka.jpg", root=root)

    assert result.data["file"] == "data/kartka.jpg"


def test_acp_tool_uses_session_root_for_sources(store, tmp_path, monkeypatch):
    """Air uruchamia agenta z katalogiem sesji jako root; cwd procesu może być gdzie indziej."""
    from excel_builders import write_generators_xlsx

    from golab.acp.tools import ToolContext, tools_for

    root = tmp_path / "sesja"
    (root / "data" / "gmina").mkdir(parents=True)
    write_generators_xlsx(root / "data" / "gmina" / "agregaty.xlsx")
    (tmp_path / "inny").mkdir()
    monkeypatch.chdir(tmp_path / "inny")

    tool = tools_for("gmina")["ingest_source"]
    result = tool.run(ToolContext(store, "gmina", root, "wójt"), tool.input(path="data/gmina/agregaty.xlsx"))

    assert {store.get(eid).source.file for eid in result.event_ids} == {"data/gmina/agregaty.xlsx"}
