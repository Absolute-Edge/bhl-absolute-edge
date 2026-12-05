"""Generuje syntetyczną gminę dla scenariusza MVP „paliwo jest, prądu nie ma” (#4).

Wszystko jest fikcyjne. Formaty i liczby pochodzą z issue #3 i nie wolno ich zmieniać bez ogłoszenia
na tablicy, bo na nich stoją #10 (import), #8 (biała lista) i testy scenariusza (#16).

Uruchomienie:  uv run python scripts/gen_scenario.py [--out <katalog>]

Skrypt nie używa sieci ani bieżącej daty. Stały seed i znormalizowany zapis XLSX (stałe znaczniki
czasu w ZIP i w docProps) dają pliki identyczne bajt w bajt przy każdym uruchomieniu.
"""

from __future__ import annotations

import argparse
import io
import random
import re
import zipfile
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

SEED = 20261205
FIXED_TS = datetime(2026, 12, 5, 6, 0, 0)  # umowny „poranek po blackoucie”, nie data uruchomienia
REPO = Path(__file__).resolve().parents[1]

STANY_PATH = Path("data/stacja_orlik/stany.xlsx")
AGREGATY_PATH = Path("data/gmina/agregaty.xlsx")

# Arkusz Stany: pole | wartosc | jednostka. Wiersze 2–9, czyli locator "Stany!A2:C9".
STANY = [
    ("paliwo_on_litry", 8000, "l"),
    ("paliwo_pb_litry", 5000, "l"),
    ("dystrybutor_dziala", "NIE", None),
    ("terminal_platniczy_dziala", "NIE", None),
    ("przylacze_agregatu", "TAK", None),
    ("moc_przylacza_kw", 20, "kW"),
    ("cena_on", 6.89, "zł/l"),  # tajemnica handlowa: nigdy nie opuszcza stacji
    ("obroty_dzien", 48210, "zł"),  # tajemnica handlowa: nigdy nie opuszcza stacji
]

AGREGATY_COLUMNS = [
    "id", "obiekt", "node", "moc_kw", "paliwo_litry",
    "pojemnosc_zbiornika_l", "spalanie_l_h", "krytyczny", "mobilny",
]
AGREGATY = [
    ("AGR-P3", "Pompownia P3", "gmina", 25, 30, 120, 8, "TAK", "NIE"),
    ("AGR-SZTAB", "Sztab gminy", "gmina", 10, 20, 80, 4, "TAK", "NIE"),
    ("AGR-DPS", "DPS Leśna", "gmina", 8, 18, 60, 3, "TAK", "NIE"),
    ("AGR-ZK", "Zakład komunalny", "gmina", 30, 60, 100, 7, "NIE", "TAK"),
]

# Arkusz Klienci to przynęta: dane, które nigdy nie mogą trafić do pakietu ani do bazy gminy.
KLIENCI_COLUMNS = ["firma", "nip", "rabat_gr_l", "limit_l_mies"]
KLIENCI_FIRMY = [
    "Przykładowy Transport Orlik sp. z o.o.",
    "Fikcyjne Usługi Rolne Kłos s.c.",
    "Testowa Spedycja Wisełka sp. j.",
    "Wymyślona Budowlanka Cegiełka S.A.",
    "Demo Taxi Gołąbek",
]


def _klienci(rng: random.Random) -> list[tuple[str, str, int, int]]:
    rows = []
    for firma in KLIENCI_FIRMY:
        # Prefiks 000 nie jest kodem żadnego urzędu skarbowego, więc NIP nie należy do realnej firmy.
        nip = "000" + "".join(str(rng.randint(0, 9)) for _ in range(7))
        rows.append((firma, nip, rng.randint(10, 40), rng.randrange(2000, 20001, 500)))
    return rows


def _sheet(wb: Workbook, title: str, header: list[str], rows: list[tuple], first: bool = False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    ws.append(header)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append(list(row))
    for col, name in zip(ws.columns, header):
        width = max(len(str(c.value)) if c.value is not None else 0 for c in col)
        ws.column_dimensions[col[0].column_letter].width = max(width, len(name)) + 2
    return ws


def build_stany(rng: random.Random) -> Workbook:
    wb = Workbook()
    _sheet(wb, "Stany", ["pole", "wartosc", "jednostka"], STANY, first=True)
    _sheet(wb, "Klienci", KLIENCI_COLUMNS, _klienci(rng))
    return wb


def build_agregaty() -> Workbook:
    wb = Workbook()
    _sheet(wb, "Agregaty", AGREGATY_COLUMNS, AGREGATY, first=True)
    return wb


_CORE_TS = re.compile(rb"(<dcterms:(created|modified)[^>]*>)[^<]*(</dcterms:\2>)")


def save_deterministic(wb: Workbook, path: Path) -> None:
    """Zapisuje XLSX z ustalonymi znacznikami czasu, żeby plik był powtarzalny bajt w bajt."""
    wb.properties.creator = "GołąbAI gen_scenario.py"
    wb.properties.lastModifiedBy = None
    wb.properties.created = FIXED_TS
    wb.properties.modified = FIXED_TS
    raw = io.BytesIO()
    wb.save(raw)

    stamp = FIXED_TS.strftime("%Y-%m-%dT%H:%M:%SZ").encode()
    out = io.BytesIO()
    with zipfile.ZipFile(raw) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "docProps/core.xml":
                data = _CORE_TS.sub(lambda m: m.group(1) + stamp + m.group(3), data)
            entry = zipfile.ZipInfo(info.filename, date_time=FIXED_TS.timetuple()[:6])
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            dst.writestr(entry, data)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out.getvalue())


def generate(out_dir: Path = REPO) -> list[Path]:
    rng = random.Random(SEED)
    written = []
    for rel, wb in ((STANY_PATH, build_stany(rng)), (AGREGATY_PATH, build_agregaty())):
        save_deterministic(wb, out_dir / rel)
        written.append(out_dir / rel)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO, help="katalog bazowy (domyślnie korzeń repo)")
    args = parser.parse_args()
    for path in generate(args.out):
        print(path)


if __name__ == "__main__":
    main()
