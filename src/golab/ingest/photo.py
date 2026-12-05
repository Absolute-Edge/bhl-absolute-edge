"""Zdjęcie zeszytu agregatu → odczyty stanu paliwa ze źródłem (zdjęcie + wiersz).

Odczyt robi model wizyjny (wstrzykiwany `reader`, prawdziwy w #49), walidację – kod. Nieczytelne pole to null,
nigdy nie zgadujemy. Niepotwierdzony odczyt nie wchodzi do rachunków, dopóki operator go nie potwierdzi (`confirm_reading`).
"""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from golab.ingest.excel import AUTHOR, source_file
from golab.planning.fuel import READING_SUBJECT, cite, fmt
from golab.schemas import Event, EventType, Source, ToolResult

Reader = Callable[[Path], dict[str, Any]]
DATE_FORMAT = "%Y-%m-%d"  # model zwraca datę w ISO
TIME_FORMAT = "%H:%M"


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _latest_generator(store, gen_id: str) -> Event | None:
    gens = [e for e in store.all(subject="agregat") if e.value.get("id") == gen_id]
    return max(gens, key=lambda e: (e.ts, e.seq), default=None)


def _reject(file: str, reason: str) -> ToolResult:
    return ToolResult(
        summary=f"Odrzucono odczyt zdjęcia {file}: {reason}. Nic nie zapisano.",
        data={"file": file, "events": [], "warnings": [reason]},
        event_ids=[],
    )


def ingest_photo(store, path: str | Path, reader: Reader, root: str | Path | None = None) -> ToolResult:
    """Narzędzie agenta: zdjęcie zeszytu → zdarzenia status/odczyt_zeszytu (niepotwierdzone)."""
    path = Path(path)
    file = source_file(path, root)
    odczyt = reader(path)
    if not isinstance(odczyt, dict) or not isinstance(odczyt.get("wiersze"), list):
        return _reject(file, "odczyt w złym formacie (oczekiwano agregat_id i listy wierszy)")

    raw_id = odczyt.get("agregat_id")
    gen_id = raw_id.strip() if isinstance(raw_id, str) else raw_id
    gen = _latest_generator(store, gen_id) if isinstance(gen_id, str) and gen_id else None
    if gen is None:
        return _reject(file, f"nieznany agregat {gen_id!r} – najpierw wczytaj arkusz agregatów (ingest_source)")
    cap = gen.value.get("pojemnosc_zbiornika_l")
    if not _is_number(cap):
        return _reject(file, f"agregat {gen_id} bez pojemności zbiornika {cite(gen.id)} – nie da się sprawdzić odczytu")

    events: list[Event] = []
    warnings: list[str] = []
    for n, row in enumerate(odczyt["wiersze"], start=1):
        where = f"wiersz {n}"
        if not isinstance(row, dict):
            warnings.append(f"{where}: nieczytelny wiersz, pominięty")
            continue
        data, godzina = row.get("data"), row.get("godzina")
        if not data or not godzina:
            warnings.append(f"{where}: brak daty lub godziny, wiersz pominięty")
            continue
        try:
            # Zapisujemy postać kanoniczną („8:00” → „08:00”), bo najnowszy odczyt wybieramy po tekście daty i godziny.
            data = datetime.strptime(data, DATE_FORMAT).strftime(DATE_FORMAT)
            godzina = datetime.strptime(godzina, TIME_FORMAT).strftime(TIME_FORMAT)
        except (TypeError, ValueError):
            warnings.append(f"{where}: nieczytelna data/godzina ({data!r} {godzina!r}), wiersz pominięty")
            continue

        litry = row.get("paliwo_litry")
        if litry is None:
            warnings.append(f"{where}: nieczytelny stan paliwa (null) – do sprawdzenia przez operatora")
        elif not _is_number(litry) or not 0 <= litry <= cap:
            warnings.append(f"{where}: stan paliwa {litry!r} poza zakresem 0–{fmt(cap)} l (zbiornik {gen_id}), wiersz pominięty")
            continue
        else:
            litry = float(litry)

        pewnosc = row.get("pewnosc")
        pewnosc = float(pewnosc) if _is_number(pewnosc) and 0 <= pewnosc <= 1 else None
        wpisal = row.get("wpisal")
        wpisal = wpisal.strip() if isinstance(wpisal, str) and wpisal.strip() else None

        value = {
            "agregat_id": gen_id,
            "data": data,
            "godzina": godzina,
            "paliwo_litry": litry,
            "wpisal": wpisal,
            "pewnosc": pewnosc,
            "odczyt": "zdjecie",
            "potwierdzone": False,
        }
        ev = store.new_event(EventType.status, READING_SUBJECT, value, Source(file=file, locator=where), AUTHOR)
        events.append(ev)

    if events:
        parts = []
        for ev in events:
            v = ev.value
            text = f"{ev.source.locator}: {v['data']} {v['godzina']}, "
            text += f"{fmt(v['paliwo_litry'])} l" if v["paliwo_litry"] is not None else "paliwo nieczytelne"
            text += f", wpisał {v['wpisal']}" if v["wpisal"] else ""
            parts.append(f"{text} {cite(ev.id)}")
        summary = (
            f"Odczytano zdjęcie {file} (agregat {gen_id}): "
            + "; ".join(parts)
            + ". Odczyty czekają na potwierdzenie operatora – do tego czasu nie wchodzą do prognozy ani planu."
        )
    else:
        summary = f"Ze zdjęcia {file} nie odczytano żadnego poprawnego wiersza (agregat {gen_id})."
    if warnings:
        summary += " Ostrzeżenia: " + "; ".join(warnings) + "."

    return ToolResult(
        summary=summary,
        data={
            "file": file,
            "agregat_id": gen_id,
            "events": [
                {
                    "id": ev.id,
                    "subject": ev.subject,
                    "file": ev.source.file,
                    "locator": ev.source.locator,
                    "paliwo_litry": ev.value["paliwo_litry"],
                }
                for ev in events
            ],
            "warnings": warnings,
        },
        event_ids=[ev.id for ev in events],
    )


def confirm_reading(store, event_id: str, operator: str) -> Event:
    """Zapisuje potwierdzenie odczytu jako NOWE zdarzenie (append-only). Wołać dopiero po zgodzie operatora (request_permission)."""
    operator = (operator or "").strip()
    if not operator:
        raise ValueError("potwierdzenie odczytu wymaga operatora")
    ev = store.get(event_id)
    if ev is None or ev.subject != READING_SUBJECT:
        raise ValueError(f"nieznany odczyt zdjęcia {event_id}")
    if ev.value.get("potwierdzone") is not False:
        raise ValueError(f"zdarzenie {cite(event_id)} jest już potwierdzeniem odczytu")
    if ev.value.get("paliwo_litry") is None:
        raise ValueError(f"odczyt {cite(event_id)} ma nieczytelny stan paliwa (null) – nie ma czego potwierdzić")
    if any(e.value.get("potwierdza") == ev.id for e in store.all(subject=READING_SUBJECT)):
        raise ValueError(f"odczyt {cite(event_id)} jest już potwierdzony")

    value = {**ev.value, "potwierdzone": True, "potwierdzil": operator, "potwierdza": ev.id}
    return store.new_event(EventType.status, READING_SUBJECT, value, ev.source, operator)
