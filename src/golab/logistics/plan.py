"""Plan operacyjny gminy (v2, #104): kolejka (#96) + dopasowanie (#102) + trasy (#103) w jednym planie do zatwierdzenia.

Rachunki robi kod, nie LLM. Id to hash treści jak w planie paliwowym, a decyzję podejmuje człowiek przez
`approve_operational_plan`/`reject_operational_plan`, po `session/request_permission`. Odrzucenie daje przeliczenie
i nowy plan, jak w #58.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from typing import Any

from golab.events.blind_spots import find_blind_spots
from golab.events.wydania import PLAN_SUBJECT
from golab.ingest.meldunki import merge_reports
from golab.logistics.match import match_resources
from golab.logistics.roads import road_network
from golab.logistics.routes import _card_lines, _zr, plan_patrol, plan_routes
from golab.planning.fuel import _latest, _trusted, cite, fmt, in_future, load_generators
from golab.planning.plan import _compute_plan
from golab.planning.situation import situation_overview
from golab.schemas import Event, EventType, Source, ToolResult

__all__ = [
    "approve_operational_plan",
    "describe_operational_plan",
    "load_operational_plan",
    "patrol_preview",
    "propose_operational_plan",
    "reject_operational_plan",
]

PLAN_SOURCE_FILE = "src/golab/logistics/plan.py"
# Domyślne godziny planu paliwowego, jak PlanInput.hours.
FUEL_PLAN_HOURS = 2.0


def _number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _when(x: Any) -> datetime | None:
    try:
        t = datetime.fromisoformat(x) if isinstance(x, str) else x
    except ValueError:
        return None
    if not isinstance(t, datetime):
        return None
    return t if t.tzinfo is not None else t.astimezone()


def _hm(iso: Any) -> str:
    t = _when(iso)
    return t.astimezone().strftime("%H:%M") if t else "?"


def _latest_events(store, type: EventType, subject: str, key) -> list[Event]:
    return list(_latest(_trusted(store.all(type=type, subject=subject), None, lambda e: True), key).values())


def _owners(store) -> dict[str, str]:
    """Węzeł grafu → placówka: kolejka podaje np. „Z1” (zbiornik) albo „AGR-P3”, a potrzebę zgłasza wodociąg."""
    owners = {e.value["zasob"]: e.node for e in store.all(subject="zapas") if isinstance(e.value.get("zasob"), str)}
    owners.update({e.value["id"]: e.value["node"] for e in store.all(subject="agregat")
                   if isinstance(e.value.get("id"), str) and isinstance(e.value.get("node"), str)})
    return owners


def _needs(store, kolejka: list[dict]) -> list[dict]:
    pos: dict[str, int] = {}
    owners = _owners(store)
    for i, it in enumerate(kolejka):
        pos.setdefault(it["node"], i)
        if it["node"] in owners:
            pos.setdefault(owners[it["node"]], i)
    needs = [{"id": e.id, "node": e.node, **e.value}
             for e in _latest_events(store, EventType.need, "potrzeba", lambda e: (e.node, e.value.get("kategoria")))]

    def key(n: dict) -> tuple:
        termin = _when(n.get("termin"))
        return (pos.get(n["node"], len(kolejka)), termin is None, termin.timestamp() if termin else 0.0, n["id"])

    return sorted(needs, key=key)


def _offers(store, reserved_id: str | None, generators: list) -> list[dict]:
    events = _latest_events(store, EventType.offer, "oferta", lambda e: (e.node, e.value.get("zasob")))
    offers = [{"id": e.id, "node": e.node, **e.value}
              for e in sorted(events, key=lambda e: (e.node, str(e.value.get("zasob"))))]
    # Krytyczny agregat pracuje u siebie, jak w _pick_power planu paliwowego.
    for g in generators:
        if g.mobilny and not g.krytyczny and g.id != reserved_id:
            offers.append({"id": g.event_id, "node": g.node, "zasob": "agregat", "ilosc_oferowana": 1, "jm": "szt",
                           "moc_kw": g.moc_kw})
    return offers


def _reserved(store):
    # shortcut: agregat dla zablokowanej stacji wybieramy prywatnym _compute_plan planu paliwowego (2 h); gdy plan
    # paliwowy wystawi publiczną rezerwację, użyć jej.
    return _compute_plan(store, FUEL_PLAN_HOURS).power


def _vehicles(store) -> list[dict]:
    events = _latest_events(store, EventType.resource, "pojazd", lambda e: e.value.get("id"))
    return sorted(({**e.value, "event_id": e.id} for e in events), key=lambda v: v["id"])


def _assign_vehicles(przydzialy: list[dict], needs: list[dict], offers: list[dict], vehicles: list[dict],
                     roads, warnings: list[str]) -> list[dict]:
    # shortcut: zapas jedzie najbliższym (od bazy do miejsca odbioru) pojazdem z rejestru o ładowności ≥ ilość i tej
    # samej jm, odbiory z jednego miejsca to jeden postój (suma musi się zmieścić); agregat jedzie z właścicielem
    # (przyjazd z match_resources). Zmienić, gdy będą prawdziwe dyspozycje pojazdów.
    full = {"ev:" + x["id"][:8]: x["id"] for x in needs + offers}
    need_by = {"ev:" + n["id"][:8]: n for n in needs}
    routes: dict[str, dict] = {}
    for p in przydzialy:  # mutuje p: dodaje "pojazd"
        if p.get("moc_kw") is not None:
            continue
        fits = [v for v in vehicles if _number(v.get("ladownosc")) and v["ladownosc"] >= p["ilosc"]
                and v.get("jm") == p.get("jm") and v.get("baza") and roads(v["baza"], p["od"]) is not None]
        if not fits:
            warnings.append(f"brak pojazdu dla {fmt(p['ilosc'])} {p.get('jm') or ''} {p['zasob']}: {p['od']} → {p['do']}".replace("  ", " "))
            continue
        v = min(fits, key=lambda v: (roads(v["baza"], p["od"]), v["id"]))
        p["pojazd"] = v["id"]
        zrodla = list(p.get("zrodla") or [])
        need = need_by.get(zrodla[0]) if zrodla else None
        ids = [full[z] for z in zrodla if z in full]
        load = [{"zasob": p["zasob"], "ilosc": p["ilosc"], "jm": p.get("jm")}]
        r = routes.setdefault(v["id"], {"id": v["id"], "baza": v["baza"], "ladownosc": v["ladownosc"], "jm": v.get("jm"),
                                        "dostepny_od": v.get("dostepny_od"), "dostepny_do": v.get("dostepny_do"),
                                        "przystanki": []})
        pickup = next((s for s in r["przystanki"] if s["node"] == p["od"] and "zabierz" in s), None)
        if pickup:
            pickup["zabierz"] += load
            pickup["zrodla"] = list(dict.fromkeys(pickup["zrodla"] + zrodla))
            pickup["event_ids"] = list(dict.fromkeys(pickup["event_ids"] + ids))
        else:
            r["przystanki"].append({"node": p["od"], "zabierz": list(load), "zrodla": zrodla, "event_ids": ids})
        r["przystanki"].append({"node": p["do"], "zostaw": load, "termin": need.get("termin") if need else None,
                                "zrodla": zrodla, "event_ids": ids})
    return list(routes.values())


def _route_arrivals(przydzialy: list[dict], needs: list[dict], trasy: list[dict]) -> None:
    """Przyjazd z karty trasy zamiast dojazdu wprost z miejsca oferty: pojazd rusza z bazy i ma inne przystanki."""
    need_ids = {"ev:" + n["id"][:8]: n["id"] for n in needs}
    for p in przydzialy:
        need_id = need_ids.get((p.get("zrodla") or [""])[0])
        for t in trasy:
            for s in t["przystanki"]:
                if (t["pojazd"] == p.get("pojazd") and s["node"] == p["do"] and "zostaw" in s["co"]
                        and need_id in s["event_ids"]):
                    p["przyjazd"] = s["przyjazd"]


def _patrols(store) -> list[dict]:
    units: dict[str, dict] = {}
    for f in merge_reports(store).data["fakty"]:
        if f["subject"] == "kurier":
            units.setdefault(f["jednostka"], {})[f["pole"]] = None if f["wartosc"] == "?" else f["wartosc"]
    return [{"id": f"patrol {u}", "baza": u, "dostepny_od": v.get("wyjazd"), "dostepny_do": v.get("powrot")}
            for u, v in sorted(units.items()) if v.get("dostepny") is True]


def _plan_id(plan: dict) -> str:
    """Hash treści bez godzin: przyjazdy liczy się od „teraz”, więc to samo przeliczone minutę później ma to samo id."""
    core = {
        "przydzialy": [{k: v for k, v in p.items() if k != "przyjazd"} for p in plan["przydzialy"]],
        "niezaspokojone": [{k: v for k, v in u.items() if k != "powod"} for u in plan["niezaspokojone"]],
        "trasy": [[t["pojazd"], [[s["node"], s["co"]] for s in t["przystanki"]]] for t in plan["trasy"]],
        "warunkowy": plan["warunkowy"],
        "event_ids": plan["event_ids"],
    }
    return "PLAN-" + hashlib.sha256(json.dumps(core, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def _compute(store, now: datetime) -> dict:
    roads = road_network(store, now)
    needs = _needs(store, situation_overview(store, now).data["kolejka"])
    power = _reserved(store)
    generators = load_generators(store)
    offers = _offers(store, power.generator_id if power else None, generators)
    m = match_resources(needs, offers, roads, now)
    warnings: list[str] = []
    ids = list(m.event_ids)
    gen = next((g for g in generators if power and g.id == power.generator_id), None)
    if gen:
        warnings.append(f"{gen.id} zarezerwowany dla {power.to_node} w planie paliwowym {cite(gen.event_id)}")
        ids.append(gen.event_id)
    warnings += m.data["ostrzezenia"]
    przydzialy = [dict(p) for p in m.data["przydzialy"]]
    routes = plan_routes(_assign_vehicles(przydzialy, needs, offers, _vehicles(store), roads, warnings), roads, now)
    trasy = list(routes.data["trasy"])
    _route_arrivals(przydzialy, needs, trasy)
    warnings += [n["powod"] for n in routes.data["niewykonalne"]]
    ids += routes.event_ids
    niewiedza = find_blind_spots(store, now).data["niewiedza"]
    for patrol in _patrols(store):
        r = plan_patrol(patrol, niewiedza, roads, now)
        trasy += r.data["trasy"]
        warnings += [n["powod"] for n in r.data["niewykonalne"]]
        ids += r.event_ids
    warnings += roads.ostrzezenia
    ids = list(dict.fromkeys(ids))
    plan = {"przydzialy": przydzialy, "niezaspokojone": m.data["niezaspokojone"], "odrzucone": m.data["odrzucone"],
            "ostrzezenia": list(dict.fromkeys(warnings)), "trasy": trasy, "warunkowy": m.data["warunkowy"],
            "zrodla": [f"ev:{i[:8]}" for i in ids], "event_ids": ids}
    return {"id": _plan_id(plan), "status": "proposed", **plan}


def _source(plan_id: str, action: str) -> Source:
    return Source(file=PLAN_SOURCE_FILE, locator=f"{action}:{plan_id}")


def _load(store, plan_id: str | None) -> tuple[dict, Event] | None:
    events = [e for e in store.all(type=EventType.plan, subject=PLAN_SUBJECT, node=store.node)
              if not in_future(e.ts) and (plan_id is None or e.value.get("id") == plan_id)]
    if not events:
        return None
    latest = max(events, key=lambda e: (e.ts, e.seq, e.value.get("status") != "proposed"))
    return dict(latest.value), latest


def _after_decisions(store, plan: dict) -> dict:
    """Plan o tej treści w jego aktualnym stanie: odrzucony dostaje następcę, zatwierdzony zostaje sobą."""
    plan_id = plan["id"]
    while (found := _load(store, plan_id)) is not None:
        current, event = found
        if current["status"] == "approved":
            return current
        if current["status"] != "rejected":
            break  # proposed: ta sama treść, odświeżamy godziny
        plan_id = "PLAN-" + hashlib.sha256(f"{plan['id']}|po:{event.id}".encode()).hexdigest()[:12]
    return {**plan, "id": plan_id}


def _decide(store, plan_id: str, status: str, operator: str, extra: dict) -> Event:
    found = _load(store, plan_id)
    if found is None:
        raise ValueError(f"nieznany plan {plan_id}")
    plan, event = found
    if plan["status"] != "proposed":
        raise ValueError(f"plan {plan_id} ma już status {plan['status']}, nie można go zmienić")
    value = {**plan, "status": status, "operator": operator, "decyzja_dla": event.id, **extra}
    return store.new_event(EventType.plan, PLAN_SUBJECT, value, _source(plan_id, f"{status}_operational_plan"), operator)


def propose_operational_plan(store, now: datetime | None = None) -> ToolResult:
    """Liczy plan operacyjny i zapisuje go jako plan/plan_operacyjny ze statusem `proposed`.
    Gdy plan o tej treści jest już zatwierdzony, zwraca go i niczego nie zapisuje."""
    now = (now or datetime.now()).astimezone()  # godziny w tekstach czyta operator: czas lokalny
    plan = _after_decisions(store, _compute(store, now))
    if plan["status"] == "proposed":
        event = store.new_event(EventType.plan, PLAN_SUBJECT, plan, _source(plan["id"], "propose_operational_plan"),
                                "propose_operational_plan")
    else:
        event = _load(store, plan["id"])[1]
    return ToolResult(summary=describe_operational_plan(plan), data={"plan": plan, "plan_event_id": event.id},
                      event_ids=[event.id, *plan["event_ids"]])


def patrol_preview(store, now: datetime | None = None) -> ToolResult:
    """Kursy dostępnych patroli po pakiety z bieżącej niewiedzy i dróg (#182). Tylko odczyt: nie zapisuje zdarzenia."""
    now = (now or datetime.now()).astimezone()  # jak w propose_operational_plan
    roads = road_network(store, now)
    niewiedza = find_blind_spots(store, now).data["niewiedza"]
    patrols = _patrols(store)
    trasy, pominiete, ostrzezenia, ids = [], [], [], []
    for patrol in patrols:
        r = plan_patrol(patrol, niewiedza, roads, now)
        trasy += r.data["trasy"]
        pominiete += r.data["pominiete"]
        ostrzezenia += [n["powod"] for n in r.data["niewykonalne"]]
        ids += r.event_ids
    ostrzezenia = list(dict.fromkeys(ostrzezenia + roads.ostrzezenia))
    ids = list(dict.fromkeys(ids))
    if patrols:
        lines = ["Podgląd tras patroli (bez zapisu):"]
        lines += [f"{t['pojazd']}: " + ", ".join(f"{s['node']} {_zr(s['zrodla'])}".rstrip() for s in t["przystanki"])
                  for t in trasy]
        lines += [f"⚠ {w}" for w in ostrzezenia]
        summary = "\n".join(lines)
    else:
        summary = "brak dostępnego patrolu"
    return ToolResult(summary=summary, data={"trasy": trasy, "pominiete": pominiete, "ostrzezenia": ostrzezenia},
                      event_ids=ids)


def load_operational_plan(store, plan_id: str | None = None) -> dict | None:
    """Najnowsza wersja planu (z polem status) albo najnowszy plan, gdy plan_id is None; None, gdy planu nie ma."""
    found = _load(store, plan_id)
    return found[0] if found else None


def approve_operational_plan(store, plan_id: str, operator: str) -> Event:
    return _decide(store, plan_id, "approved", operator, {})


def reject_operational_plan(store, plan_id: str, operator: str, reason: str | None = None) -> Event:
    return _decide(store, plan_id, "rejected", operator, {"powod": reason} if reason else {})


def describe_operational_plan(plan: dict) -> str:
    """Tekst z samego kodu, pokazywany w oknie zatwierdzenia; każda liczba ma źródło, gdy znamy id."""

    def cites(zrodla) -> str:
        return " ".join(f"[{z}]" for z in zrodla or [])

    lines = [f"Plan operacyjny {plan['id']} ({plan['status']})" + (", warunkowy" if plan.get("warunkowy") else "")]
    if plan["przydzialy"]:
        lines.append("Przydziały:")
        for n, p in enumerate(plan["przydzialy"], 1):
            moc = f" {fmt(p['moc_kw'])} kW" if p.get("moc_kw") is not None else ""
            jm = f" {p['jm']}" if p.get("jm") else ""
            pojazd = f", pojazd {p['pojazd']}" if p.get("pojazd") else ""
            lines.append(f"  {n}. {p['zasob']}{moc} {p['od']} → {p['do']}: {fmt(p['ilosc'])}{jm}, "
                         f"przyjazd {_hm(p.get('przyjazd'))}{pojazd} {cites(p.get('zrodla'))}".rstrip())
    else:
        lines.append("Przydziały: brak")
    need_cites = {x["potrzeba"]: list(x.get("zrodla") or [])[:1] for x in plan["przydzialy"] + plan["niezaspokojone"]}
    if plan["niezaspokojone"]:
        lines.append("Niezaspokojone:")
        lines += [f"  - {u['potrzeba']}: {u['powod']} {cites(u.get('zrodla'))}".rstrip() for u in plan["niezaspokojone"]]
    if plan["odrzucone"]:
        lines.append("Odrzuceni kandydaci:")
        lines += [f"  - {o['potrzeba']}: {o['powod']} {cites(need_cites.get(o['potrzeba']))}".rstrip() for o in plan["odrzucone"]]
    if plan["trasy"]:
        lines.append("Trasy:")
        lines += ["  " + line for t in plan["trasy"] for line in _card_lines(t, datetime.now().astimezone())]
    if plan["ostrzezenia"]:
        lines.append("Ostrzeżenia:")
        lines += [f"  ⚠ {w}" for w in plan["ostrzezenia"]]
    return "\n".join(lines)
