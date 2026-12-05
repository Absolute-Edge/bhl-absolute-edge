"""Import Excela placówki do zdarzeń ze źródłem (plik + komórki).

Agent czyta to, co placówka już ma; nie edytuje jej plików. Brakująca lub nieczytelna komórka
jest pomijana z ostrzeżeniem – nigdy nie wstawiamy 0 w miejsce braku danych.
Filtr białej listy robi `golab.profiles` przy eksporcie, nie ingest.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from golab.schemas import Event, EventType, Source, ToolResult

AUTHOR = "ingest_source"

# Arkusze, których nie czytamy nigdy (dane klientów zostają w placówce).
SKIPPED_SHEETS = {"klienci"}
# Zdjęcia zeszytu agregatu czyta model wizyjny (`ingest/photo.py`).
PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png"}

STATION_HEADER = ("pole", "wartosc")
GENERATOR_TEXT = ("id", "obiekt", "node")
GENERATOR_NUMBERS = ("moc_kw", "paliwo_litry", "pojemnosc_zbiornika_l", "spalanie_l_h")
GENERATOR_BOOLS = ("krytyczny", "mobilny")
GENERATOR_HEADER = GENERATOR_TEXT + GENERATOR_NUMBERS + GENERATOR_BOOLS
# Po tych kolumnach rozpoznajemy arkusz agregatów; brak pozostałych to ostrzeżenie, nie odrzucenie pliku.
GENERATOR_REQUIRED = ("id", "paliwo_litry", "spalanie_l_h")
GENERATOR_OWNER = "wlasciciel"
# Opcjonalny czas pomiaru (kolumna agregatów albo pole stanu stacji). Bez niego świeżość liczy się od wczytania pliku.
MEASURED_AT = "czas_pomiaru"

_TRUE = {"tak", "t", "true", "prawda", "yes"}
_FALSE = {"nie", "n", "false", "falsz", "no"}
_MAX_HEADER_SCAN = 10


class Unreadable(ValueError):
    """Komórki nie da się bezpiecznie zinterpretować."""


@dataclass
class _Parsed:
    events: list[Event] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped_sheets: list[str] = field(default_factory=list)


def _norm(text: Any) -> str:
    """Nagłówek bez wielkości liter i polskich znaków, spacje jako „_” („Czas pomiaru” → „czas_pomiaru”)."""
    s = re.sub(r"\s+", "_", str(text or "").strip().lower().replace("ł", "l"))
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _is_empty(raw: Any) -> bool:
    return raw is None or (isinstance(raw, str) and not raw.strip())


def to_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        s = _norm(raw)
        if s in _TRUE:
            return True
        if s in _FALSE:
            return False
    raise Unreadable(f"oczekiwano TAK/NIE, jest {raw!r}")


def to_float(raw: Any) -> float:
    if isinstance(raw, bool):
        raise Unreadable(f"oczekiwano liczby, jest {raw!r}")
    if isinstance(raw, (int, float)):
        value = float(raw)
    elif isinstance(raw, str):
        try:
            value = float(raw.replace(" ", "").replace(" ", "").replace(",", "."))
        except ValueError:
            raise Unreadable(f"oczekiwano liczby, jest {raw!r}") from None
    else:
        raise Unreadable(f"oczekiwano liczby, jest {raw!r}")
    if not math.isfinite(value):
        raise Unreadable(f"oczekiwano liczby, jest {raw!r}")
    return value


def to_scalar(raw: Any) -> bool | float:
    """Wartość z arkusza stanów: TAK/NIE → bool, liczba → float. Tekst bez znaczenia → Unreadable."""
    try:
        return to_bool(raw)
    except Unreadable:
        pass
    try:
        return to_float(raw)
    except Unreadable:
        raise Unreadable(f"oczekiwano liczby albo TAK/NIE, jest {raw!r}") from None


def to_time(raw: Any) -> str:
    """Komórka z datą albo tekst ISO („2026-12-05 06:00”) → ISO ze strefą; czas bez strefy to czas lokalny placówki."""
    if isinstance(raw, datetime):
        value = raw
    elif isinstance(raw, str):
        try:
            value = datetime.fromisoformat(raw.strip())
        except ValueError:
            raise Unreadable(f"oczekiwano daty i godziny (RRRR-MM-DD GG:MM), jest {raw!r}") from None
    else:
        raise Unreadable(f"oczekiwano daty i godziny, jest {raw!r}")
    return value.astimezone().isoformat() if value.tzinfo is None else value.isoformat()


def source_file(path: Path, root: str | Path | None = None) -> str:
    """Ścieżka względem katalogu węzła `root` (domyślnie bieżącego), a plik spoza niego – sama nazwa.

    Nigdy ścieżka bezwzględna: /home/<login> albo C:/Users/<imię> wyszłyby w pakiecie poza placówkę, a ten sam
    plik czytany z CLI i z Air dostawałby różne źródło, więc różne id zdarzenia i duble po imporcie.
    """
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(Path(root or Path.cwd()).resolve()).as_posix()
    except ValueError:
        return resolved.name


def _find_header(ws: Worksheet, required: tuple[str, ...]) -> tuple[int, list[str]] | None:
    """Numer wiersza nagłówka (od 1) i znormalizowane nazwy kolumn, jeśli są w nim wszystkie `required`."""
    for row_no, row in enumerate(ws.iter_rows(max_row=_MAX_HEADER_SCAN, values_only=True), start=1):
        header = [_norm(c) for c in row]
        if all(name in header for name in required):
            return row_no, header
    return None


def _data_rows(ws: Worksheet, header_row: int):
    for row_no, row in enumerate(ws.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
        if all(_is_empty(c) for c in row):
            continue
        yield row_no, row


def _cell(row: tuple, header: list[str], name: str) -> Any:
    if name not in header:
        return None
    idx = header.index(name)
    return row[idx] if idx < len(row) else None


def _last_col(header: list[str]) -> str:
    return get_column_letter(max(i for i, h in enumerate(header, start=1) if h))


def _parse_station(store, ws: Worksheet, file: str, header_row: int, header: list[str], out: _Parsed) -> None:
    """Arkusz `pole | wartosc` → jedno zdarzenie stanu: `stan_stacji` na stacji (MVP), `stan_placowki` gdzie indziej (#93).

    Opcjonalna kolumna `czas_pomiaru` (karta placówki v2): bierzemy najstarszy czas, żeby wiek danych nie był zaniżony.
    """
    from golab.ingest.card import outside_whitelist, state_subject

    value: dict[str, bool | float | str] = {}
    rows: list[int] = []
    times: list[str] = []
    for row_no, row in _data_rows(ws, header_row):
        key = str(_cell(row, header, "pole") or "").strip()
        if not key:
            out.warnings.append(f"{ws.title}!A{row_no}: brak nazwy pola, wiersz pominięty")
            continue
        rows.append(row_no)
        raw = _cell(row, header, "wartosc")
        if _is_empty(raw):
            out.warnings.append(f"{ws.title}!B{row_no} ({key}): brak wartości, pole pominięte")
            continue
        try:
            value[key] = to_time(raw) if key == MEASURED_AT else to_scalar(raw)
        except Unreadable as e:
            out.warnings.append(f"{ws.title}!B{row_no} ({key}): {e}, pole pominięte")
            continue
        if not _is_empty(when := _cell(row, header, MEASURED_AT)):
            try:
                times.append(to_time(when))
            except Unreadable as e:
                out.warnings.append(f"{ws.title}!{row_no} ({key}.{MEASURED_AT}): {e}, czas pominięty")
    if times and MEASURED_AT not in value:
        value[MEASURED_AT] = min(times, key=datetime.fromisoformat)
    if not value:
        out.warnings.append(f"{ws.title}: brak czytelnych pól stanu")
        return
    locator = f"{ws.title}!A{rows[0]}:{_last_col(header)}{rows[-1]}"
    out.warnings.extend(outside_whitelist(store.node, value, locator))
    subject = state_subject(store.node)
    out.events.append(store.new_event(EventType.status, subject, value, Source(file=file, locator=locator), AUTHOR))


def _parse_generators(store, ws: Worksheet, file: str, header_row: int, header: list[str], out: _Parsed) -> None:
    last_col = _last_col(header)
    for row_no, row in _data_rows(ws, header_row):
        locator = f"{ws.title}!A{row_no}:{last_col}{row_no}"
        gen_id = str(_cell(row, header, "id") or "").strip()
        if not gen_id:
            out.warnings.append(f"{locator}: brak id agregatu, wiersz pominięty")
            continue
        value: dict[str, Any] = {}
        for name in GENERATOR_HEADER:
            raw = _cell(row, header, name)
            if _is_empty(raw):
                out.warnings.append(f"{locator} ({gen_id}.{name}): brak wartości, pole pominięte")
                continue
            try:
                if name in GENERATOR_NUMBERS:
                    value[name] = to_float(raw)
                elif name in GENERATOR_BOOLS:
                    value[name] = to_bool(raw)
                else:
                    value[name] = str(raw).strip()
            except Unreadable as e:
                out.warnings.append(f"{locator} ({gen_id}.{name}): {e}, pole pominięte")
        if not _is_empty(raw := _cell(row, header, MEASURED_AT)):
            try:
                value[MEASURED_AT] = to_time(raw)
            except Unreadable as e:
                out.warnings.append(f"{locator} ({gen_id}.{MEASURED_AT}): {e}, pole pominięte")
        if not _is_empty(raw := _cell(row, header, GENERATOR_OWNER)):  # v2 §3.2, opcjonalna
            value[GENERATOR_OWNER] = str(raw).strip()
        out.events.append(store.new_event(EventType.status, "agregat", value, Source(file=file, locator=locator), AUTHOR))


_PARSERS = (
    (STATION_HEADER, _parse_station),
    (GENERATOR_REQUIRED, _parse_generators),
)


def _parse_reports(store, ws: Worksheet, file: str, header_row: int, header: list[str], out: _Parsed) -> None:
    """Arkusz Meldunki służb (#97): jedno zdarzenie na wiersz, zły wiersz odpada z ostrzeżeniem."""
    from golab.ingest.meldunki import _read_row

    for row_no, row in _data_rows(ws, header_row):
        if (ev := _read_row(store, ws.title, row_no, row, header, file, out.warnings)) is not None:
            out.events.append(ev)


def _all_parsers():
    # Import w funkcji: card i meldunki importują z excel.
    from golab.ingest.card import table_parsers  # karta placówki i rejestr gminy (#93)
    from golab.ingest.meldunki import HEADER as REPORTS_HEADER

    # Meldunki przed stanem stacji: ich nagłówki zawierają „pole | wartosc”, więc zostałyby wzięte za stan stacji.
    return ((REPORTS_HEADER, _parse_reports),) + _PARSERS + table_parsers()


def _parse(store, path: str | Path, only=None, root: str | Path | None = None) -> _Parsed:
    path = Path(path)
    file = source_file(path, root)
    out = _Parsed()
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            if _norm(ws.title) in SKIPPED_SHEETS:
                out.skipped_sheets.append(ws.title)
                continue
            for required, parser in _all_parsers():
                if only is not None and parser is not only:
                    continue
                found = _find_header(ws, required)
                if found:
                    parser(store, ws, file, *found, out)
                    break
    finally:
        wb.close()
    return out


def ingest_station_excel(store, path: str | Path, root: str | Path | None = None) -> list[Event]:
    """Arkusz stanów stacji → jedno zdarzenie status/stan_stacji ze wszystkimi polami."""
    return _parse(store, path, only=_parse_station, root=root).events


def ingest_generators_excel(store, path: str | Path, root: str | Path | None = None) -> list[Event]:
    """Arkusz agregatów → jedno zdarzenie status/agregat na wiersz."""
    return _parse(store, path, only=_parse_generators, root=root).events


def ingest_source(store, path: str | Path, reader=None, root: str | Path | None = None) -> ToolResult:
    """Narzędzie agenta: wczytuje Excela, parser wybiera po nagłówkach arkusza, nie po nazwie pliku.

    Zdjęcie (.jpg/.png) idzie do modelu wizyjnego `reader` (prawdziwy w #49); bez niego nic nie zapisujemy.
    `root` to katalog węzła (w ACP katalog sesji): źródło zdarzenia to ścieżka względem niego.
    """
    path = Path(path)
    if path.suffix.lower() in PHOTO_SUFFIXES:
        if reader is None:
            file = source_file(path, root)
            msg = f"{file} to zdjęcie: do odczytu potrzebny lokalny model wizyjny (#49), którego ten węzeł jeszcze nie ma. Nic nie zapisano."
            return ToolResult(summary=msg, data={"file": file, "events": [], "warnings": [msg]}, event_ids=[])
        from golab.ingest.photo import ingest_photo  # import w funkcji: photo importuje z excel

        return ingest_photo(store, path, reader, root)
    out = _parse(store, path, root=root)
    file = source_file(path, root)

    counts: dict[str, int] = {}
    for ev in out.events:
        counts[ev.subject] = counts.get(ev.subject, 0) + 1

    if out.events:
        what = ", ".join(f"{n}× {subject}" for subject, n in counts.items())
        summary = f"Wczytano {file}: {what}."
    else:
        summary = (
            f"Nie rozpoznano formatu pliku {file}: brak arkusza stanów (pole | wartosc), agregatów ({' | '.join(GENERATOR_HEADER)}) "
            "ani arkusza karty placówki, rejestru gminy lub meldunków służb (docs/wersja_v2.md §3, §5)."
        )
    if out.skipped_sheets:
        summary += f" Pominięto arkusze {', '.join(out.skipped_sheets)} (dane klientów nie są importowane)."
    if out.warnings:
        summary += " Ostrzeżenia: " + "; ".join(out.warnings) + "."

    return ToolResult(
        summary=summary,
        data={
            "file": file,
            "events": [
                {"id": ev.id, "subject": ev.subject, "file": ev.source.file, "locator": ev.source.locator} for ev in out.events
            ],
            "warnings": out.warnings,
            "skipped_sheets": out.skipped_sheets,
        },
        event_ids=[ev.id for ev in out.events],
    )
