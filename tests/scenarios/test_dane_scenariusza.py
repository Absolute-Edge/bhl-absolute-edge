"""Kryteria akceptacji #4: dane są powtarzalne, zgodne z formatem z #3 i dają złotą prawdę scenariusza.

Rachunek jest tu policzony ręcznie, niezależnie od kodu gminy (#11, #12), żeby sprawdzał same dane.
"""

import importlib.util
import zipfile
from pathlib import Path

import pytest
from openpyxl import load_workbook

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("gen_scenario", REPO / "scripts" / "gen_scenario.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)

STANY = REPO / gen.STANY_PATH
AGREGATY = REPO / gen.AGREGATY_PATH


def _rows(path: Path, sheet: str) -> list[dict]:
    ws = load_workbook(path, read_only=True)[sheet]
    header, *rows = ws.iter_rows(values_only=True)
    return [dict(zip(header, r)) for r in rows]


def _content(path: Path) -> dict[str, bytes]:
    """Rozpakowana treść XLSX: niezależna od wersji zlib, więc test przechodzi na każdym systemie."""
    with zipfile.ZipFile(path) as z:
        return {name: z.read(name) for name in z.namelist()}


def test_generator_is_deterministic_and_matches_committed_files(tmp_path):
    first = [_content(p) for p in gen.generate(tmp_path / "a")]
    second = [_content(p) for p in gen.generate(tmp_path / "b")]
    assert first == second, "dwa uruchomienia skryptu dały różne pliki"
    assert first == [_content(STANY), _content(AGREGATY)], (
        "pliki w data/ nie odpowiadają skryptowi: uruchom uv run python scripts/gen_scenario.py"
    )


def test_stany_format_from_issue_3():
    ws = load_workbook(STANY, read_only=True)["Stany"]
    assert [c.value for c in ws[1]] == ["pole", "wartosc", "jednostka"]
    stany = {r["pole"]: r["wartosc"] for r in _rows(STANY, "Stany")}
    assert list(stany) == [
        "paliwo_on_litry", "paliwo_pb_litry", "dystrybutor_dziala", "terminal_platniczy_dziala",
        "przylacze_agregatu", "moc_przylacza_kw", "cena_on", "obroty_dzien",
    ]  # 8 wierszy, czyli Stany!A2:C9
    assert stany["dystrybutor_dziala"] == "NIE" and stany["przylacze_agregatu"] == "TAK"


def test_klienci_bait_sheet_exists_and_is_separate():
    klienci = _rows(STANY, "Klienci")
    assert len(klienci) == 5
    assert all(k["nip"].startswith("000") and len(k["nip"]) == 10 for k in klienci)
    stany_values = {str(r["wartosc"]) for r in _rows(STANY, "Stany")}
    assert not stany_values & {k["nip"] for k in klienci}


def test_agregaty_format_from_issue_3():
    ws = load_workbook(AGREGATY, read_only=True)["Agregaty"]
    assert [c.value for c in ws[1]] == gen.AGREGATY_COLUMNS
    assert [r["id"] for r in _rows(AGREGATY, "Agregaty")] == ["AGR-P3", "AGR-SZTAB", "AGR-DPS", "AGR-ZK"]


def test_golden_truth_from_data():
    stany = {r["pole"]: r["wartosc"] for r in _rows(STANY, "Stany")}
    agr = {r["id"]: r for r in _rows(AGREGATY, "Agregaty")}

    # Zablokowany zasób: paliwo jest, dystrybutor nie działa, jest przyłącze 20 kW.
    assert (stany["paliwo_on_litry"], stany["paliwo_pb_litry"], stany["moc_przylacza_kw"]) == (8000, 5000, 20)

    # Zasilanie stacji: jedyny mobilny agregat, 2 h pracy.
    mobile = [a for a in agr.values() if a["mobilny"] == "TAK"]
    assert [a["id"] for a in mobile] == ["AGR-ZK"]
    zk = mobile[0]
    assert zk["moc_kw"] >= stany["moc_przylacza_kw"]
    assert 2 * zk["spalanie_l_h"] == 14

    # Kolejka: krytyczne agregaty według czasu do wyczerpania, tankowanie do pełna.
    critical = [a for a in agr.values() if a["krytyczny"] == "TAK"]
    queue = sorted(
        (a["paliwo_litry"] / a["spalanie_l_h"], a["id"], a["pojemnosc_zbiornika_l"] - a["paliwo_litry"])
        for a in critical
    )
    assert queue == [(3.75, "AGR-P3", 90), (5.0, "AGR-SZTAB", 60), (6.0, "AGR-DPS", 42)]
    assert sum(liters for *_, liters in queue) == 192


@pytest.mark.parametrize("path", [STANY, AGREGATY])
def test_no_runtime_dates_in_files(path):
    props = load_workbook(path).properties
    assert props.created == gen.FIXED_TS and props.modified == gen.FIXED_TS
