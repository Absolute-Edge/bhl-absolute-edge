"""Karta jednostki (#183): wszystko, co gmina wie o jednej placówce albo węźle grafu, każdy fakt z ev:. Tylko odczyt."""

from __future__ import annotations

from datetime import UTC, datetime

from golab.ingest.meldunki import merge_reports
from golab.planning.fuel import in_future, measured_at
from golab.planning.impact import impact_analysis
from golab.planning.situation import _snapshot
from golab.schemas import Event, EventType, ToolResult

SKIP = {"czas_pomiaru", "_pochodzi_z", "id", "node", "zasob", "krytyczny", "jm"}
AGREGAT_POLA = {"paliwo_litry": "l", "spalanie_l_h": "l/h", "moc_kw": "kW", "pojemnosc_zbiornika_l": "l"}
PLACOWKA_POLA = ("id", "nazwa", "typ", "klasa", "ludzie", "ludzie_lezacy", "stan", "wiek_min", "zrodla")


def _ev(eid: str) -> str:
    return "ev:" + eid[:8]


def _stan(pole, wartosc, jm, ev: Event, **extra) -> dict:
    return {"pole": pole, "wartosc": wartosc, "jm": jm, "czas_pomiaru": measured_at(ev)[0].isoformat(),
            "zrodlo": _ev(ev.id), **extra}


def _own_states(store, node: str, now: datetime) -> list[tuple[Event, dict]]:
    """Stany z pakietów placówki: każde pole statusu i każdy zapas (ilość albo autonomia w h)."""
    out = []
    for ev in store.all(type=EventType.status, node=node):
        if in_future(ev.ts, now) or ev.subject == "import_pakietu":
            continue
        v = ev.value
        if ev.subject == "zapas":
            if "ilosc" in v:
                out.append((ev, _stan(f"zapas {v.get('zasob')}", v["ilosc"], v.get("jm"), ev)))
            elif "autonomia_h" in v:
                out.append((ev, _stan(f"zapas {v.get('zasob')}", v["autonomia_h"], "h", ev)))
            continue
        out += [(ev, _stan(k, x, None, ev)) for k, x in v.items() if k not in SKIP]
    return out


def _gmina_states(store, node: str, now: datetime) -> list[tuple[Event, dict]]:
    """Agregaty z rejestru gminy przypisane do jednostki i połączone meldunki (radio, telefon, patrol)."""
    out = []
    for ev in store.all(type=EventType.status, subject="agregat"):
        if ev.value.get("node") == node and not in_future(ev.ts, now):
            out += [(ev, _stan(f"{ev.value.get('id')} {k}", ev.value[k], jm, ev))
                    for k, jm in AGREGAT_POLA.items() if k in ev.value]
    for f in merge_reports(store).data["fakty"]:
        if f.get("jednostka") != node or f.get("subject") == "droga":
            continue
        newest = max((store.get(i) for i in f["event_ids"]), key=lambda e: (measured_at(e)[0], e.seq))
        out.append((newest, _stan(f["pole"], f["wartosc"], f.get("jm"), newest, status=f["status"],
                                  kanaly=f["kanaly"], zrodla=[_ev(i) for i in f["event_ids"]])))
    return out


def _latest_states(pairs: list[tuple[Event, dict]]) -> list[dict]:
    """Najnowszy odczyt każdego pola (czas pomiaru, potem kolejność w dzienniku)."""
    best: dict[str, tuple] = {}
    for ev, s in pairs:
        key = (measured_at(ev)[0], ev.seq)
        if s["pole"] not in best or key >= best[s["pole"]][0]:
            best[s["pole"]] = (key, s)
    return [best[p][1] for p in sorted(best)]


def _last_bundle(store, node: str) -> dict | None:
    imports = [ev for ev in store.all(type=EventType.status, subject="import_pakietu") if ev.value.get("od") == node]
    if not imports:
        return None
    ev = max(imports, key=lambda e: (e.ts, e.seq))
    v = ev.value
    return {"od": node, "utworzony": v.get("utworzony"), "zaimportowany": ev.ts.isoformat(), "plik": v.get("plik"),
            "dodane": v.get("dodane"), "podpisany": v.get("podpisany"), "zrodla": [_ev(ev.id)]}


def _termin(place: dict | None, impact_row: dict | None) -> dict | None:
    if place and place.get("najwczesniej_min"):
        return {"termin_min": place["najwczesniej_min"], "termin_max": place["najwczesniej_max"],
                "przyczyna": place["przyczyna"], "zrodla": place["zrodla"]}
    if impact_row and impact_row.get("termin_min"):
        return {"termin_min": impact_row["termin_min"], "termin_max": impact_row["termin_max"],
                "przyczyna": impact_row["przyczyna"], "zrodla": impact_row["zrodla"]}
    return None


def _hm(iso: str | None) -> str:
    return f"{datetime.fromisoformat(iso).astimezone():%H:%M}" if iso else "?"


def node_card(store, node: str, now: datetime | None = None) -> ToolResult:
    """Karta jednostki: rejestr, ostatnie stany, termin utraty funkcji, zależności w obie strony, kolejka, ostatni pakiet."""
    now = now or datetime.now(UTC)
    snap, warnings, _ = _snapshot(store, now)
    impact = impact_analysis(store, now)
    place = next((p for p in snap["placowki"] if p["id"] == node), None)
    impact_row = next((p for p in impact.data["placowki"] if p["id"] == node), None)
    stany = _latest_states(_own_states(store, node, now) + _gmina_states(store, node, now))
    zalezy_od = [z for z in snap["zaleznosci"] if z["do"] == node]
    dla = [z for z in snap["zaleznosci"] if z["od"] == node]
    if not (place or impact_row or stany or zalezy_od or dla):
        msg = f"Nie znam jednostki {node!r}: nie ma jej w rejestrze gminy, w grafie zależności ani w meldunkach."
        return ToolResult(summary=msg, data={"node": node, "blad": msg}, event_ids=[])
    kolejka = [k for k in snap["kolejka"] if k["node"] == node or node in k["odblokowuje"]]
    termin = _termin(place, impact_row)
    data = {
        "node": node, "teraz": snap["teraz"],
        "placowka": {k: place.get(k) for k in PLACOWKA_POLA} if place and place.get("typ") else None,
        "stany": stany, "termin": termin, "zalezy_od": zalezy_od, "dla": dla, "kolejka": kolejka,
        "niewiedza": [n for n in snap["niewiedza"] if n["node"] == node],
        "ostatni_pakiet": _last_bundle(store, node),
    }
    name = (data["placowka"] or {}).get("nazwa") or node
    cause = termin and (f"przez {' → '.join(termin['przyczyna'])}" if len(termin["przyczyna"]) > 1
                        else f"({', '.join(termin['przyczyna']) or 'własny termin'})")
    parts = [f"{name}: " + (f"traci funkcję o {_hm(termin['termin_min'])} {cause} "
                            + "".join(f"[{z}]" for z in termin["zrodla"]) if termin else "brak znanego terminu")]
    if zalezy_od:
        parts.append("Zależy od " + ", ".join(f"{z['od']} ({z['rodzaj']}, stan {z['stan']}) [{z['zrodla'][0]}]" for z in zalezy_od))
    if dla:
        parts.append("Od niej zależą " + ", ".join(f"{z['do']} [{z['zrodla'][0]}]" for z in dla))
    if kolejka:
        parts.append("W kolejce: " + "; ".join(k["czynnosc"] for k in kolejka))
    parts.append(f"Stanów {len(stany)}, ostatni pakiet: "
                 + (f"zaimportowany o {_hm(data['ostatni_pakiet']['zaimportowany'])} [{data['ostatni_pakiet']['zrodla'][0]}]"
                    if data["ostatni_pakiet"] else "brak"))
    summary = ". ".join(parts) + "."
    if warnings:
        summary += " Ostrzeżenia: " + "; ".join(warnings) + "."
    full = {ev.id[:8]: ev.id for ev in store.all()}
    ids = sorted(full[r[3:]] for r in _refs(data) if r[3:] in full)
    return ToolResult(summary=summary, data=data, event_ids=ids)


def _refs(data: dict) -> set[str]:
    """Wszystkie ev: z karty, żeby event_ids zawierały tylko to, co karta naprawdę cytuje."""
    found: set[str] = set()

    def walk(x):
        if isinstance(x, str) and x.startswith("ev:"):
            found.add(x)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(data)
    return found
