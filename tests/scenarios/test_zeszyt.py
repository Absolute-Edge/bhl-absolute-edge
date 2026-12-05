"""Złota prawda zeszytu agregatu DPS (#48) jest spójna z danymi gminy (#4).

Test nie potrzebuje Pillow: sprawdza tylko JSON i obecność zdjęć. Obrazy generuje
`uv run scripts/gen_zeszyt.py`.
"""

import importlib.util
import json
import re
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ZESZYT = REPO / "data" / "dps" / "zeszyt_agregatu"
_spec = importlib.util.spec_from_file_location("gen_scenario", REPO / "scripts" / "gen_scenario.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)

DPS = dict(zip(gen.AGREGATY_COLUMNS, next(a for a in gen.AGREGATY if a[0] == "AGR-DPS")))
EXPECTED = json.loads((ZESZYT / "oczekiwane.json").read_text(encoding="utf-8"))


def test_contract_and_files():
    assert list(EXPECTED) == ["kartka1.png", "kartka2.png", "kartka3.png"]
    for name, page in EXPECTED.items():
        assert (ZESZYT / name).stat().st_size < 300_000, name
        assert set(page) == {"agregat_id", "wiersze"} and page["agregat_id"] == "AGR-DPS"
        for row in page["wiersze"]:
            assert set(row) == {"data", "godzina", "paliwo_litry", "wpisal", "pewnosc"}
            datetime.strptime(f"{row['data']} {row['godzina']}", "%Y-%m-%d %H:%M")
            assert re.fullmatch(r"\d\d:\d\d", row["godzina"]) and row["pewnosc"] is None
            litry = row["paliwo_litry"]
            assert litry is None or 0 <= litry <= DPS["pojemnosc_zbiornika_l"]


def test_kartka1_ends_with_current_state():
    rows = EXPECTED["kartka1.png"]["wiersze"]
    last = rows[-1]
    assert datetime.fromisoformat(f"{last['data']}T{last['godzina']}") == gen.FIXED_TS
    assert last["paliwo_litry"] == DPS["paliwo_litry"] == 18
    # Zużycie między wpisami = spalanie × godziny (3 l/h), czyli dziennik zgadza się z agregaty.xlsx.
    for a, b in zip(rows, rows[1:]):
        hours = (
            datetime.fromisoformat(f"{b['data']}T{b['godzina']}")
            - datetime.fromisoformat(f"{a['data']}T{a['godzina']}")
        ).total_seconds() / 3600
        assert a["paliwo_litry"] - b["paliwo_litry"] == DPS["spalanie_l_h"] * hours


def test_kartka2_is_same_page_as_kartka1():
    assert EXPECTED["kartka2.png"] == EXPECTED["kartka1.png"]


def test_kartka3_correction_and_illegible():
    litry = [r["paliwo_litry"] for r in EXPECTED["kartka3.png"]["wiersze"]]
    assert litry == [60.0, 58.5, 57.0, None]  # poprawka 56 → 57, nieczytelny wpis → null
