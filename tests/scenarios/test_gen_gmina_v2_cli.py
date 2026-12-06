"""#140: generator v2 dla testu na 2 laptopy (#139): dane na „teraz”, jedna karta, pusta karta do wypełnienia."""

from __future__ import annotations

from datetime import datetime, timedelta

from openpyxl import load_workbook

from golab.events.store import EventStore
from golab.ingest.excel import ingest_source
from golab.planning.situation import situation_snapshot
from golab.profiles import load_profiles
from golab.sync.bundle import apply_bundle, preview_export
from test_gmina_v2 import GMINA_FILES, _content, gen


def test_only_one_card_goes_flat_to_out_dir(tmp_path):
    written = gen.main(["--teraz", "--tylko", "apteka-lipowa", "--out", str(tmp_path)])

    assert written == [tmp_path / "apteka-lipowa.xlsx"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["apteka-lipowa.xlsx"]


def test_only_gmina_writes_the_five_gmina_files(tmp_path):
    written = gen.main(["--teraz", "--tylko", "gmina", "--out", str(tmp_path)])

    assert sorted(p.name for p in written) == sorted(f"{n}.xlsx" for n in GMINA_FILES)


def test_teraz_puts_measurements_45_minutes_before_now(tmp_path):
    before = datetime.now().replace(second=0, microsecond=0)
    gen.main(["--teraz", "--tylko", "apteka-lipowa", "--out", str(tmp_path)])

    stany = load_workbook(tmp_path / "apteka-lipowa.xlsx")["Stany"]
    czas = [r[3] for r in stany.iter_rows(min_row=2, values_only=True)][0]
    assert before - timedelta(minutes=46) <= czas <= datetime.now() - timedelta(minutes=44)


def test_card_made_now_reaches_gmina_fresh(tmp_path):
    gen.main(["--teraz", "--tylko", "apteka-lipowa", "--out", str(tmp_path / "a")])
    gen.main(["--teraz", "--tylko", "gmina", "--out", str(tmp_path / "b")])
    gmina = EventStore(tmp_path / "gmina.db", "gmina")
    for name in GMINA_FILES:
        assert not ingest_source(gmina, tmp_path / "b" / f"{name}.xlsx", root=tmp_path).data.get("warnings")
    apteka = EventStore(tmp_path / "apteka.db", "apteka-lipowa")
    report = ingest_source(apteka, tmp_path / "a" / "apteka-lipowa.xlsx", root=tmp_path)
    bundle = preview_export(apteka, load_profiles()["apteka-lipowa"], "gmina")
    apply_bundle(gmina, bundle, None, "apteka.golab")

    swiezosc = {w["node"]: w for w in situation_snapshot(gmina)["swiezosc"]}
    assert not report.data.get("warnings") and bundle.events
    assert swiezosc["apteka-lipowa"]["stan"] == "ok" and swiezosc["apteka-lipowa"]["wiek_min"] <= 46


def test_blank_card_keeps_sheets_headers_and_row_names_without_values(tmp_path):
    gen.main(["--pusta", "--tylko", "apteka-lipowa", "--out", str(tmp_path)])

    wb = load_workbook(tmp_path / "apteka-lipowa.xlsx")
    assert wb.sheetnames == ["Stany", "Zapasy", "Potrzeby"]
    stany = list(wb["Stany"].iter_rows(values_only=True))
    assert stany[0] == tuple(gen.STANY_COLUMNS)
    assert [r[0] for r in stany[1:]] == ["prad_z_sieci", "lodowka_dziala", "temperatura_lodowki_c", "sprzedaz"]
    assert all(r[1] is None and r[3] is None for r in stany[1:])  # wartość i czas pomiaru wpisuje operator
    assert [r[2] for r in stany[1:]] == [None, None, "°C", "zł"]  # jednostka zostaje


def test_repo_files_still_match_default_generator(tmp_path):
    for path in gen.generate(tmp_path):
        assert _content(gen.REPO / path.relative_to(tmp_path)) == _content(path)  # treść, nie bajty zipa (Windows)


def test_water_utility_has_a_short_name():
    names = {row[0]: row[1] for row in gen.PLACOWKI}

    assert names["wodociag"] == "Wodociągi MPGK Chełm"
