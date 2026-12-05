"""Buildery mini-Exceli w formacie z #3 (stany stacji, agregaty gminy)."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook


STATION_ROWS = [
    ("paliwo_on_litry", 8000, "l"),
    ("paliwo_pb_litry", 5000, "l"),
    ("dystrybutor_dziala", "NIE", ""),
    ("terminal_platniczy_dziala", "NIE", ""),
    ("przylacze_agregatu", "TAK", ""),
    ("moc_przylacza_kw", 20, "kW"),
    ("cena_on", 6.89, "zł/l"),
    ("obroty_dzien", 48210, "zł"),
]

GENERATOR_HEADER = ["id", "obiekt", "node", "moc_kw", "paliwo_litry", "pojemnosc_zbiornika_l", "spalanie_l_h", "krytyczny", "mobilny"]
GENERATOR_ROWS = [
    ["AGR-P3", "Pompownia P3", "wodociag", 25, 30, 120, 8, "TAK", "NIE"],
    ["AGR-SZTAB", "Sztab gminy", "gmina", 10, 20, 80, 4, "TAK", "NIE"],
    ["AGR-DPS", "DPS Leśna", "dps-lesna", 8, 18, 60, 3, "TAK", "NIE"],
    ["AGR-ZK", "Zakład komunalny", "gmina", 30, 60, 100, 7, "NIE", "TAK"],
]


def write_station_xlsx(path: Path, rows=STATION_ROWS, with_clients: bool = True) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Stany"
    ws.append(["pole", "wartosc", "jednostka"])
    for row in rows:
        ws.append(list(row))
    if with_clients:
        kl = wb.create_sheet("Klienci")
        kl.append(["firma", "nip", "rabat", "limit"])
        kl.append(["Transport Przynęta Sp. z o.o.", "5260000000", 0.07, 30000])
    wb.save(path)
    return path


def write_generators_xlsx(path: Path, rows=GENERATOR_ROWS) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Agregaty"
    ws.append(GENERATOR_HEADER)
    for row in rows:
        ws.append(list(row))
    wb.save(path)
    return path
