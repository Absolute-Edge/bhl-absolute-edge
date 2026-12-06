"""Służby w obrazie gminy (#189): rejestr `sluzba_rejestr` i meldunki kanałów (radio, telefon, patrol) w jednym wierszu.

Łączenie kanałów i wariant pesymistyczny robi `merge_reports` (ingest/meldunki.py); tu tylko układamy fakty per jednostka.
Jednostka znana tylko z meldunków (bez wiersza w sluzby.xlsx) też trafia na listę, z rodzajem „?” (None).
"""

from __future__ import annotations

from datetime import datetime

from golab.ingest.card import SERVICE_KINDS
from golab.ingest.meldunki import merge_reports
from golab.planning.fuel import _latest, _trusted, measured_at
from golab.schemas import Event, EventType

REGISTRY = "sluzba_rejestr"
KURIER_POLA = ("dostepny", "wyjazd", "powrot")
# Pole faktu → klucz w wierszu służby: zasoby do dyspozycji gminy, stan obiektu (szpital), kurier pakietów.
GROUP = {"zasoby_sluzby": "zasoby", "stan_szpitala": "stan", "kurier": "kurier"}
ORDER = {k: i for i, k in enumerate(SERVICE_KINDS)}


def _ev(eid: str) -> str:
    return "ev:" + eid[:8]


def services_registry(store, warnings: list[str] | None = None) -> dict[str, Event]:
    """Najnowszy wiersz rejestru służb na id. Rejestr prowadzi gmina: obce węzły i czas z przyszłości odpadają."""
    events = _trusted(store.all(type=EventType.status, subject=REGISTRY), warnings,
                      lambda e: e.node == store.node, "rejestr służb prowadzi gmina")
    return _latest(events, key=lambda e: e.value.get("id") or None)


def _row(sid: str, reg: Event | None, facts: list[dict], store, now: datetime) -> tuple[dict, list[str]]:
    v = reg.value if reg else {}
    row = {"id": sid, "nazwa": v.get("nazwa") or sid, "rodzaj": v.get("rodzaj"), "baza": v.get("baza"),
           "kanal_kontaktu": v.get("kanal_kontaktu"), "ostatni_meldunek": None, "wiek_h": None, "kanaly": [],
           "wiarygodnosc": None, "zasoby": {}, "stan": {}, "kurier": None, "sprzecznosci": [], "zrodla": []}
    ids = [reg.id] if reg else []
    events: list[Event] = []
    for f in facts:
        group = GROUP.get(f["subject"])
        if group == "kurier":
            row["kurier"] = row["kurier"] or dict.fromkeys(KURIER_POLA)
            row["kurier"][f["pole"]] = None if f["wartosc"] == "?" else f["wartosc"]
        elif group:
            row[group][f["pole"]] = f["wartosc"]
        if f["status"] == "sprzeczne":
            row["sprzecznosci"].append({"pole": f["pole"], "przyjeta": f["wartosc"], "wersje": [
                {"kanal": w["kanal"], "wartosc": w["wartosc"], "ev": _ev(w["event_id"])} for w in f["wersje"]]})
        row["kanaly"] += f["kanaly"]
        ids += f["event_ids"]
        events += [e for e in map(store.get, f["event_ids"]) if e is not None]
    if events:
        newest = max(events, key=lambda e: (measured_at(e)[0], e.seq))
        t = measured_at(newest)[0]
        row.update(ostatni_meldunek=t.isoformat(), wiek_h=round((now - t).total_seconds() / 3600, 1),
                   wiarygodnosc=newest.value.get("wiarygodnosc"))
    row["kanaly"] = sorted(set(row["kanaly"]))
    ids = list(dict.fromkeys(ids))
    row["zrodla"] = [_ev(i) for i in ids]
    return row, ids


def services_snapshot(store, now: datetime, warnings: list[str] | None = None) -> tuple[list[dict], list[str]]:
    """Lista służb do migawki (`snapshot.sluzby`) i pełne id cytowanych zdarzeń."""
    registry = services_registry(store, warnings)
    by_unit: dict[str, list[dict]] = {}
    for f in merge_reports(store).data["fakty"]:
        if f["subject"] in GROUP:
            by_unit.setdefault(f["jednostka"], []).append(f)
    rows, cited = [], []
    for sid in set(registry) | set(by_unit):
        row, ids = _row(sid, registry.get(sid), by_unit.get(sid, []), store, now)
        rows.append(row)
        cited += ids
    rows.sort(key=lambda r: (ORDER.get(r["rodzaj"], len(ORDER)), r["id"]))
    return rows, list(dict.fromkeys(cited))


def category(fid: str, typ, gmina_node: str, services: set[str]) -> str:
    """placowka | sluzba | gmina. Szpital zostaje w kolejce jako placówka klasy A, ale kategorią jest służba."""
    if fid == gmina_node:
        return "gmina"
    return "sluzba" if fid in services or typ == "szpital" else "placowka"
