"""Mapa niewiedzy: placówki bez świeżych meldunków albo bez kluczowych pól. Rachunki robi kod, nie LLM."""

from __future__ import annotations

from datetime import UTC, datetime

from golab.planning.fuel import STALE_AFTER_H, in_future, measured_at
from golab.schemas import Event, EventType, ToolResult

REGISTRY_SUBJECT = "placowka_rejestr"
# Ile godzin dane danego rodzaju są aktualne; szybko zmienne stany krócej niż domyślne STALE_AFTER_H.
STALE_AFTER_H_BY_SUBJECT = {"zapas": 3.0}
# Pola, bez których nie da się ocenić placówki: brak = „?”, nigdy 0 ani „w porządku”.
CRITICAL_FIELDS = {"zapas": ("ilosc",), "stan_stacji": ("dystrybutor_dziala",)}
PATROL_CHANNELS = ("patrol", "pakiet", "kurier")
KLASA_ORDER = {"A": 0, "B": 1, "C": 2}
RODZAJ_ORDER = {"nigdy": 0, "stare": 1, "brak_pola": 2}


def _cite(event_id: str) -> str:
    return "ev:" + event_id[:8]


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _registry(store, now: datetime, warnings: list[str]) -> dict[str, Event]:
    """Najnowszy wiersz rejestru każdej placówki. Rejestr prowadzi gmina, więc obce węzły i czas z przyszłości odpadają."""
    latest: dict[str, Event] = {}
    for ev in store.all(type=EventType.status, subject=REGISTRY_SUBJECT):
        fid = ev.value.get("id")
        if ev.node != store.node:
            warnings.append(f"rejestr z węzła {ev.node} [{_cite(ev.id)}] pominięty – rejestr prowadzi gmina")
        elif in_future(ev.ts, now):
            warnings.append(f"rejestr [{_cite(ev.id)}] ma czas z przyszłości, pominięty – sprawdź zegar")
        elif not isinstance(fid, str) or not fid:
            warnings.append(f"rejestr [{_cite(ev.id)}] bez id placówki, pominięty")
        elif fid not in latest or (ev.ts, ev.seq) >= (latest[fid].ts, latest[fid].seq):
            latest[fid] = ev
    return latest


def _action(kanal: str) -> tuple[str, str]:
    """Kanał kontaktu z rejestru: radio → zapytać przez radio, inaczej (brak lub patrol) → kurs patrolu."""
    if kanal and not any(c in kanal.lower() for c in PATROL_CHANNELS):
        return "radio", f"zapytaj przez: {kanal}"
    return "patrol", "kurs patrolu: zabierz pakiet"


def _latest_per_key(reports: list[Event]) -> list[Event]:
    latest: dict[tuple, Event] = {}
    for ev in reports:
        key = (ev.subject, ev.value.get("zasob") or ev.value.get("id"))
        if key not in latest or (measured_at(ev)[0], ev.seq) >= (measured_at(latest[key])[0], latest[key].seq):
            latest[key] = ev
    return list(latest.values())


def _item(fid, reg, akcja, rodzaj, opis, prog_h, now, ev=None, subject=None, pole=None) -> dict:
    """Jedna pozycja mapy. Bez meldunku (rodzaj „nigdy”) pola czasu zostają puste."""
    t, real = measured_at(ev) if ev else (None, None)
    return {
        "node": fid,
        "nazwa": reg.value.get("nazwa"),
        "klasa": reg.value.get("klasa"),
        "rodzaj": rodzaj,
        "subject": subject,
        "pole": pole,
        "opis": opis,
        "ostatni": t.isoformat() if t else None,
        "wiek_h": round((now - t).total_seconds() / 3600, 1) if t else None,
        "prog_h": prog_h,
        "akcja": akcja[1],
        "akcja_typ": akcja[0],
        "pomiar": real,
        "zrodla": [_cite(reg.id)] + ([_cite(ev.id)] if ev else []),
    }


def _sort_key(item: dict) -> tuple:
    return (KLASA_ORDER.get(item["klasa"], 3), RODZAJ_ORDER[item["rodzaj"]], -(item["wiek_h"] or 0), item["node"])


def expects_reports(reg: Event) -> bool:
    """Pusta komórka oczekiwany_meldunek_h w rejestrze: od tej pozycji (np. osiedla) nie oczekujemy meldunków."""
    o = reg.value.get("oczekiwany_meldunek_h")
    return not (o is None or (isinstance(o, str) and not o.strip()))


def find_blind_spots(store, now: datetime | None = None) -> ToolResult:
    """Czego gmina nie wie: placówki, które nie meldowały, meldują stare dane albo mają puste pole krytyczne."""
    now = now or datetime.now(UTC)
    warnings: list[str] = []
    registry = _registry(store, now, warnings)
    items, cited, checked = [], [], 0
    for fid, reg in registry.items():
        if fid == store.node:
            continue
        if not expects_reports(reg):
            continue
        o = reg.value.get("oczekiwany_meldunek_h")
        checked += 1
        raw = reg.value.get("kanal_kontaktu")
        akcja = _action(raw.strip() if isinstance(raw, str) else "")
        fac_h = o if _is_number(o) else STALE_AFTER_H
        reports = [ev for ev in store.all(node=fid) if not in_future(ev.ts, now)]
        if not reports:
            items.append(_item(fid, reg, akcja, "nigdy", f"{fid}: nigdy nie meldował", fac_h, now))
            cited.append(reg.id)
            continue
        for ev in _latest_per_key(reports):
            label = ev.value.get("zasob") or ev.value.get("id") or ev.subject
            prog = min(fac_h, STALE_AFTER_H_BY_SUBJECT.get(ev.subject, STALE_AFTER_H))
            age = (now - measured_at(ev)[0]).total_seconds() / 3600
            if age > prog:
                opis = f"{fid}: {label} brak świeżych danych od {age:.1f} h (próg {prog:g} h)"
                items.append(_item(fid, reg, akcja, "stare", opis, prog, now, ev, ev.subject))
                cited += [reg.id, ev.id]
            for field in CRITICAL_FIELDS.get(ev.subject, ()):
                if ev.subject == "zapas" and ev.value.get("krytyczny") is False:
                    continue
                if ev.subject == "zapas" and _is_number(ev.value.get("autonomia_h")):
                    continue  # zapas zgłoszony jako autonomia (np. chłód apteki) nie ma ilości
                if ev.value.get(field) is None:
                    opis = f"{fid}: {label} {field} ?"
                    items.append(_item(fid, reg, akcja, "brak_pola", opis, prog, now, ev, ev.subject, field))
                    cited += [reg.id, ev.id]
    items.sort(key=_sort_key)
    if not registry:
        summary = "Brak rejestru placówek (status/placowka_rejestr): nie wiem, od kogo oczekiwać meldunków."
    elif not checked:
        summary = "Żadna placówka z rejestru nie ma oczekiwanego meldunku (oczekiwany_meldunek_h): nie ma kogo pytać."
    elif items:
        summary = "Czego nie wiemy: " + "; ".join(
            f"{it['opis']} {' '.join('[' + z + ']' for z in it['zrodla'])} → {it['akcja']}" for it in items
        ) + "."
    else:
        summary = f"Wszystkie placówki z rejestru ({checked}) meldowały w progach świeżości."
    if warnings:
        summary += " Ostrzeżenia: " + "; ".join(warnings) + "."
    return ToolResult(
        summary=summary,
        data={"niewiedza": items, "oczekiwane": checked, "ostrzezenia": warnings},
        event_ids=list(dict.fromkeys(cited)),
    )
