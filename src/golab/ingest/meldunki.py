"""Meldunki służb (szpital, OSP, policja) z arkusza `Meldunki` i łączenie kanałów.

Jeden wiersz to jedno zdarzenie ze źródłem (plik + wiersz). `merge_reports` łączy ten sam fakt z kilku kanałów:
zgodne → potwierdzone, sprzeczne → wariant pesymistyczny do rachunku, a wszystkie wersje idą do ostrzeżenia.
"""

from __future__ import annotations

import functools
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from golab.ingest.excel import (
    MEASURED_AT,
    Unreadable,
    _cell,
    _data_rows,
    _find_header,
    _is_empty,
    _last_col,
    _norm,
    source_file,
    to_bool,
    to_float,
    to_time,
)
from golab.planning.fuel import cite, fmt, measured_at
from golab.schemas import Event, EventType, Source, ToolResult

AUTHOR = "ingest_meldunki"
HEADER = ("jednostka", "typ", "kanal", "pole", "wartosc")
# typ z arkusza → (type, subject) zdarzenia
SUBJECTS = {
    "stan_szpitala": (EventType.status, "stan_szpitala"),
    "zasoby_sluzby": (EventType.status, "zasoby_sluzby"),
    "droga": (EventType.status, "droga"),
    "kurier": (EventType.resource, "kurier"),
}
# Zamknięta lista pól na typ (bez danych pacjentów i nazwisk). Rodzaj mówi, jak czytać wartość i co jest wariantem pesymistycznym:
# "min" liczba, mniej = gorzej; "max" liczba, więcej = gorzej; "bool" TAK/NIE, NIE = gorzej; "czas" data i godzina, później = gorzej.
FIELDS = {
    "stan_szpitala": {
        "prad_sieciowy": "bool",
        "agregat_dziala": "bool",
        "paliwo_l": "min",
        "autonomia_h": "min",
        "pacjenci_zalezni_od_pradu": "max",
        "wolne_lozka": "min",
    },
    "zasoby_sluzby": {"agregat_kw": "min", "agregat_dostepny": "bool", "paliwo_l": "min", "transport_paliwa_l": "min", "pojazdy_dostepne": "min"},
    "kurier": {"dostepny": "bool", "wyjazd": "czas", "powrot": "czas"},
}
# Droga: pole to kod odcinka (np. D-12), wartosc to stan z zamkniętej listy, od najgorszego.
ROAD_STATES = ("zablokowana", "ograniczona", "przejezdna")
ROAD_SEGMENT = re.compile(r"^[A-Z]{1,3}-\d{1,4}$")
# Wiarygodność z kanału: podpisany pakiet i obserwacja na miejscu ponad radio i telefon, a te ponad relację z drugiej ręki.
CREDIBILITY = {
    "pakiet": "wysoka",
    "osobiscie": "wysoka",
    "patrol": "wysoka",
    "radio": "srednia",
    "telefon": "srednia",
    "kurier": "srednia",
    "posrednio": "niska",
}
# Meldunki o tym samym fakcie starsze niż najnowszy o więcej niż tyle godzin są nieaktualne, a nie sprzeczne.
MERGE_WINDOW_H = 1.0


def _txt(raw: Any) -> str:
    return "" if _is_empty(raw) else str(raw).strip()


def _kind(typ: str, pole: str) -> str:
    return "droga" if typ == "droga" else FIELDS[typ][pole]


def _pokaz(x: Any) -> str:
    if isinstance(x, bool):
        return "TAK" if x else "NIE"
    if isinstance(x, float):
        return fmt(x)
    return str(x)


def _parse_value(kind: str, raw: Any) -> Any:
    if kind == "droga":
        s = _norm(raw)
        if s not in ROAD_STATES:
            raise Unreadable(f"oczekiwano jednego z: {', '.join(ROAD_STATES)}, jest {raw!r}")
        return s
    if kind == "bool":
        return to_bool(raw)
    if kind == "czas":
        return to_time(raw)
    return to_float(raw)


def _read_row(store, sheet: str, row_no: int, row: tuple, header: list[str], file: str, warnings: list[str]) -> Event | None:
    locator = f"{sheet}!A{row_no}:{_last_col(header)}{row_no}"
    get = functools.partial(_cell, row, header)

    raw_typ = get("typ")
    typ = _norm(raw_typ)
    if typ not in SUBJECTS:
        warnings.append(f"{locator}: typ {_txt(raw_typ)!r} spoza listy ({', '.join(SUBJECTS)}), wiersz odrzucony")
        return None
    jednostka = _txt(get("jednostka"))
    if not jednostka:
        warnings.append(f"{locator}: brak jednostki, wiersz odrzucony")
        return None

    raw_pole = get("pole")
    if typ == "droga":
        pole = _txt(raw_pole).upper()
        if not ROAD_SEGMENT.match(pole):
            warnings.append(f"{locator}: odcinek {_txt(raw_pole)!r} nierozpoznany, wiersz odrzucony")
            return None
    else:
        pole = _norm(raw_pole)
        if pole not in FIELDS[typ]:
            warnings.append(f"{locator}: pole {_txt(raw_pole)!r} spoza listy dla {typ}, wiersz odrzucony")
            return None
    kind = _kind(typ, pole)

    kanal = _norm(get("kanal"))
    if kanal not in CREDIBILITY:
        warnings.append(f"{locator}: kanał {kanal!r} nieznany, wiarygodność niska")
    value: dict[str, Any] = {"jednostka": jednostka, "typ": typ, "pole": pole, "wiarygodnosc": CREDIBILITY.get(kanal, "niska")}
    if kanal:
        value["kanal"] = kanal

    raw = get("wartosc")
    if _is_empty(raw):
        warnings.append(f"{locator} ({jednostka}.{pole}): brak wartości, w obrazie „?”")
    else:
        try:
            value["wartosc"] = _parse_value(kind, raw)
        except Unreadable as e:
            warnings.append(f"{locator} ({jednostka}.{pole}): {e}, wartość pominięta")

    raw_t = get(MEASURED_AT)
    if not _is_empty(raw_t):
        try:
            value[MEASURED_AT] = to_time(raw_t)
        except Unreadable as e:
            warnings.append(f"{locator} ({jednostka}.{pole}): {MEASURED_AT}: {e}, pominięto")
    for name in ("przekazal", "jm"):
        if text := _txt(get(name)):
            value[name] = text

    type_, subject = SUBJECTS[typ]
    return store.new_event(type_, subject, value, Source(file=file, locator=locator), AUTHOR)


def ingest_meldunki(store, path: str | Path, root: str | Path | None = None) -> ToolResult:
    """Arkusz `Meldunki` → jedno zdarzenie na wiersz; zły wiersz odrzucamy z ostrzeżeniem, nie cały arkusz."""
    path = Path(path)
    file = source_file(path, root)
    events: list[Event] = []
    warnings: list[str] = []
    found_sheet = False
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            found = _find_header(ws, HEADER)
            if found is None:
                continue
            found_sheet = True
            header_row, header = found
            for row_no, row in _data_rows(ws, header_row):
                if (ev := _read_row(store, ws.title, row_no, row, header, file, warnings)) is not None:
                    events.append(ev)
    finally:
        wb.close()

    if not found_sheet:
        summary = f"Nie rozpoznano arkusza Meldunki w {file} (kolumny: {', '.join(HEADER)})."
    else:
        counts: dict[str, int] = {}
        for ev in events:
            counts[ev.subject] = counts.get(ev.subject, 0) + 1
        what = ", ".join(f"{n}× {subject}" for subject, n in counts.items()) or "brak poprawnych wierszy"
        summary = f"Wczytano {file}: {what}."
    if warnings:
        summary += " Ostrzeżenia: " + "; ".join(warnings) + "."

    return ToolResult(
        summary=summary,
        data={
            "file": file,
            "events": [{"id": ev.id, "subject": ev.subject, "file": ev.source.file, "locator": ev.source.locator} for ev in events],
            "warnings": warnings,
        },
        event_ids=[ev.id for ev in events],
    )


def _order(ev: Event) -> tuple[datetime, int]:
    return measured_at(ev)[0], ev.seq


def _pessimistic(kind: str, values: list[Any]) -> Any:
    if kind == "droga":
        return min(values, key=ROAD_STATES.index)
    if kind == "min":
        return min(values)
    if kind == "max":
        return max(values)
    if kind == "bool":
        return all(values)
    return max(values, key=datetime.fromisoformat)  # czas


def _merge_fact(evs: list[Event]) -> tuple[dict[str, Any], list[str]]:
    newest = max(evs, key=_order)
    t0 = measured_at(newest)[0]
    window = [ev for ev in evs if measured_at(ev)[0] >= t0 - timedelta(hours=MERGE_WINDOW_H)]

    # Na kanał zostaje najnowszy meldunek z wartością.
    last: dict[str, Event] = {}
    for ev in window:
        if "wartosc" not in ev.value:
            continue
        kanal = ev.value.get("kanal", "")
        if kanal not in last or _order(ev) > _order(last[kanal]):
            last[kanal] = ev
    versions = [
        {"kanal": k, "wartosc": ev.value["wartosc"], "wiarygodnosc": ev.value["wiarygodnosc"], "event_id": ev.id}
        for k, ev in sorted(last.items())
    ]
    values = [v["wartosc"] for v in versions]
    fact: dict[str, Any] = {
        "subject": newest.subject,
        "jednostka": newest.value["jednostka"],
        "pole": newest.value["pole"],
        "jm": newest.value.get("jm"),
        "kanaly": [v["kanal"] for v in versions],
        "wersje": versions,
        "event_ids": [ev.id for ev in window],
        "ostrzezenie": None,
    }
    if not versions:
        fact.update(wartosc="?", status="brak wartości")
    elif all(v == values[0] for v in values):
        n = len(versions)
        fact.update(wartosc=values[0], status=f"potwierdzone {n} kanałami" if n >= 2 else "jeden kanał")
    else:
        worst = _pessimistic(_kind(newest.value["typ"], newest.value["pole"]), values)
        wersje = ", ".join(f"{v['kanal']}: {_pokaz(v['wartosc'])} {cite(v['event_id'])}" for v in versions)
        fact.update(
            wartosc=worst,
            status="sprzeczne",
            ostrzezenie=f"{newest.subject} {fact['jednostka']}.{fact['pole']}: sprzeczne meldunki {wersje}; "
            f"do rachunku wariant pesymistyczny {_pokaz(worst)}",
        )
    return fact, fact["event_ids"]


def merge_reports(store) -> ToolResult:
    """Łączy meldunki wszystkich kanałów w fakty; status/droga od innych autorów (np. drogi.xlsx) pomija."""
    groups: dict[tuple, list[Event]] = {}
    for ev in store.all(node=store.node):
        if ev.author != AUTHOR:
            continue
        key = ("droga", ev.value["pole"]) if ev.subject == "droga" else (ev.subject, ev.value["jednostka"], ev.value["pole"])
        groups.setdefault(key, []).append(ev)

    facts: list[dict[str, Any]] = []
    warnings: list[str] = []
    event_ids: dict[str, None] = {}
    for key in sorted(groups, key=lambda k: tuple(map(str, k))):
        fact, used = _merge_fact(groups[key])
        facts.append(fact)
        if fact["ostrzezenie"]:
            warnings.append(fact["ostrzezenie"])
        event_ids.update(dict.fromkeys(used))

    confirmed = sum(f["status"].startswith("potwierdzone") for f in facts)
    conflicts = sum(f["status"] == "sprzeczne" for f in facts)
    summary = f"Połączono meldunki: {len(facts)} faktów, potwierdzonych {confirmed}, sprzecznych {conflicts}."
    if warnings:
        summary += " Ostrzeżenia: " + "; ".join(warnings) + "."
    return ToolResult(summary=summary, data={"fakty": facts, "warnings": warnings}, event_ids=list(event_ids))
