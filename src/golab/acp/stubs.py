"""Atrapy narzędzi obszaru 3 i czarnej skrzynki, dopóki ich PR-y (#22, #24, #26, #28) nie są na main.

Zwracają złotą prawdę scenariusza z #3/#19, ale cytują prawdziwe zdarzenia z bazy, żeby walidator cytatów
działał tak samo jak na docelowych funkcjach. Do usunięcia w #14.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from golab.schemas import (
    Event,
    EventType,
    FuelingSlot,
    Plan,
    PowerAssignment,
    Source,
    ToolResult,
)

AUTHOR = "atrapa"
PLAN_SUBJECT = "plan_paliwowy"

_STATION = {
    "paliwo_on_litry": 8000.0,
    "paliwo_pb_litry": 5000.0,
    "dystrybutor_dziala": False,
    "terminal_platniczy_dziala": False,
    "przylacze_agregatu": True,
    "moc_przylacza_kw": 20.0,
    "cena_on": 6.89,
    "obroty_dzien": 48210.0,
}
_GENERATORS = [
    {"id": "AGR-P3", "obiekt": "Pompownia P3", "node": "gmina", "moc_kw": 25.0, "paliwo_litry": 30.0,
     "pojemnosc_zbiornika_l": 120.0, "spalanie_l_h": 8.0, "krytyczny": True, "mobilny": False},
    {"id": "AGR-SZTAB", "obiekt": "Sztab gminy", "node": "gmina", "moc_kw": 10.0, "paliwo_litry": 20.0,
     "pojemnosc_zbiornika_l": 80.0, "spalanie_l_h": 4.0, "krytyczny": True, "mobilny": False},
    {"id": "AGR-DPS", "obiekt": "DPS Leśna", "node": "gmina", "moc_kw": 8.0, "paliwo_litry": 18.0,
     "pojemnosc_zbiornika_l": 60.0, "spalanie_l_h": 3.0, "krytyczny": True, "mobilny": False},
    {"id": "AGR-ZK", "obiekt": "Zakład komunalny", "node": "gmina", "moc_kw": 30.0, "paliwo_litry": 60.0,
     "pojemnosc_zbiornika_l": 100.0, "spalanie_l_h": 7.0, "krytyczny": False, "mobilny": True},
]
_QUEUE = [("AGR-P3", "Pompownia P3", 3.75, 90.0), ("AGR-SZTAB", "Sztab gminy", 5.0, 60.0), ("AGR-DPS", "DPS Leśna", 6.0, 42.0)]


def _cite(event_id: str) -> str:
    return f"[ev:{event_id[:8]}]"


def _fmt(x: float) -> str:
    return f"{round(float(x), 2):g}"


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def ingest_source(store, path: str | Path) -> ToolResult:
    """Nie czyta Excela: zapisuje złotą prawdę z pliku stacji albo agregatów, rozpoznając go po nazwie."""
    path = Path(path)
    file = _rel(path)
    if "agregat" in path.name:
        events = [
            store.new_event(EventType.status, "agregat", g, Source(file=file, locator=f"Agregaty!A{row}:I{row}"), AUTHOR)
            for row, g in enumerate(_GENERATORS, start=2)
        ]
    elif "stan" in path.name:
        events = [store.new_event(EventType.status, "stan_stacji", _STATION, Source(file=file, locator="Stany!A2:C9"), AUTHOR)]
    else:
        return ToolResult(summary=f"Nie rozpoznano formatu pliku {file}.", data={"file": file, "events": []}, event_ids=[])
    summary = f"Wczytano {file}: {len(events)}× {events[0].subject}."
    if events[0].subject == "stan_stacji":
        summary += " Pominięto arkusze Klienci (dane klientów nie są importowane)."
    return ToolResult(
        summary=summary,
        data={"file": file, "events": [{"id": e.id, "subject": e.subject, "locator": e.source.locator} for e in events]},
        event_ids=[e.id for e in events],
    )


def _latest(store, subject: str, key: Callable[[dict], Any]) -> dict[Any, Any]:
    latest: dict[Any, Any] = {}
    for ev in store.all(subject=subject):
        latest[key(ev.value)] = ev
    return latest


def blocked_resources_report(store) -> ToolResult:
    stations = [ev for ev in _latest(store, "stan_stacji", lambda v: None).values()]
    if not stations:
        return ToolResult(summary="Brak zablokowanego paliwa w znanych stanach stacji.", data={"blocked": [], "warnings": []}, event_ids=[])
    ev = stations[0]
    blocked = {
        "node": "stacja-orlik",
        "fuel": {"on": 8000.0, "pb": 5000.0},
        "przylacze_agregatu": True,
        "moc_przylacza_kw": 20.0,
        "reason": "8000 l ON i 5000 l PB, dystrybutor bez zasilania, przyłącze 20 kW",
        "event_ids": [ev.id],
    }
    return ToolResult(
        summary=f"Zablokowane paliwo: stacja-orlik: {blocked['reason']} {_cite(ev.id)}.",
        data={"blocked": [blocked], "warnings": []},
        event_ids=[ev.id],
    )


def forecast_generators(store) -> ToolResult:
    events = _latest(store, "agregat", lambda v: v.get("id"))
    rows = [(gid, obiekt, hours, events[gid]) for gid, obiekt, hours, _ in _QUEUE if gid in events]
    if not rows:
        return ToolResult(summary="Brak agregatów krytycznych z kompletnymi danymi.", data={"generators": [], "warnings": []}, event_ids=[])
    items = [
        f"{i}. {gid} ({obiekt}): {_fmt(h)} h ({_fmt(ev.value['paliwo_litry'])} l / {_fmt(ev.value['spalanie_l_h'])} l/h) {_cite(ev.id)}"
        for i, (gid, obiekt, h, ev) in enumerate(rows, start=1)
    ]
    return ToolResult(
        summary="Agregaty krytyczne według czasu do wyczerpania paliwa: " + "; ".join(items) + ".",
        data={
            "generators": [
                {"id": gid, "obiekt": obiekt, "hours_left": h, "paliwo_litry": ev.value["paliwo_litry"],
                 "spalanie_l_h": ev.value["spalanie_l_h"], "event_id": ev.id}
                for gid, obiekt, h, ev in rows
            ],
            "warnings": [],
        },
        event_ids=[ev.id for *_, ev in rows],
    )


def fuel_plan_report(store, hours: float = 2.0) -> ToolResult:
    generators = _latest(store, "agregat", lambda v: v.get("id"))
    if not generators:
        return ToolResult(summary="Brak danych agregatów – nie da się policzyć planu.", data={"plan": None}, event_ids=[])
    stations = list(_latest(store, "stan_stacji", lambda v: None).values())
    warnings = [] if stations else ["brak stanu stacji – najpierw import pakietu ze stacji"]
    queue = [
        FuelingSlot(order=i, generator_id=gid, obiekt=obiekt, hours_left=h, liters=liters,
                    event_ids=[generators[gid].id] if gid in generators else [])
        for i, (gid, obiekt, h, liters) in enumerate(_QUEUE, start=1)
    ]
    sources = [e.id for e in stations] + [generators[g].id for g in ("AGR-ZK", *[q[0] for q in _QUEUE]) if g in generators]
    plan_id = "plan-" + hashlib.sha256(json.dumps([hours, sources]).encode()).hexdigest()[:8]
    plan = Plan(
        id=plan_id,
        status="proposed",
        power=PowerAssignment(generator_id="AGR-ZK", to_node="stacja-orlik", hours=2.0, fuel_needed_l=14.0),
        queue=queue,
        warnings=warnings,
        source_event_ids=sources,
    )
    event = store.new_event(EventType.plan, PLAN_SUBJECT, plan.model_dump(mode="json"),
                            Source(file="src/golab/acp/stubs.py", locator=f"propose_fuel_plan:{plan_id}"), AUTHOR)
    return ToolResult(
        summary=describe_plan(plan),
        data={"plan": plan.model_dump(mode="json"), "plan_event_id": event.id, "freshness_warnings": []},
        event_ids=[event.id, *sources],
    )


def describe_plan(plan: Plan) -> str:
    lines = [f"Plan {plan.id} ({plan.status})"]
    if plan.power:
        p = plan.power
        lines.append(f"Zasilanie: {p.generator_id} → {p.to_node} na {_fmt(p.hours)} h, zużyje {_fmt(p.fuel_needed_l)} l z własnego zbiornika")
    lines.append("Kolejka tankowania (najpierw te, którym paliwo skończy się najszybciej):")
    lines += [f"  {s.order}. {s.generator_id} ({s.obiekt}): paliwa na {_fmt(s.hours_left)} h, zatankować {_fmt(s.liters)} l" for s in plan.queue]
    lines.append(f"Razem z dystrybutora: {_fmt(sum(s.liters for s in plan.queue))} l")
    lines += [f"  ⚠ {w}" for w in plan.warnings]
    return "\n".join(lines)


def load_plan(store, plan_id: str) -> tuple[Plan, Event] | None:
    plans = [e for e in store.all(type=EventType.plan, subject=PLAN_SUBJECT) if e.value.get("id") == plan_id]
    if not plans:
        return None
    latest = plans[-1]
    return Plan.model_validate({k: v for k, v in latest.value.items() if k in Plan.model_fields}), latest


def _decide(store, plan_id: str, status: str, operator: str, extra: dict) -> Event:
    found = load_plan(store, plan_id)
    if found is None:
        raise ValueError(f"nieznany plan {plan_id}")
    plan, event = found
    if plan.status != "proposed":
        raise ValueError(f"plan {plan_id} ma już status {plan.status}, nie można go zmienić")
    value = {**event.value, "status": status, "operator": operator, "decyzja_dla": event.id, **extra}
    return store.new_event(EventType.plan, PLAN_SUBJECT, value,
                           Source(file="src/golab/acp/stubs.py", locator=f"{status}_plan:{plan_id}"), operator)


def approve_plan(store, plan_id: str, operator: str) -> Event:
    return _decide(store, plan_id, "approved", operator, {})


def reject_plan(store, plan_id: str, operator: str, reason: str | None = None) -> Event:
    return _decide(store, plan_id, "rejected", operator, {"powod": reason} if reason else {})


class NullBlackBox:
    def __init__(self, path: str | Path, node: str) -> None:
        pass

    def prompt(self, session: str, text: str) -> int:
        return 0

    def call_tool(self, session: str, name: str, fn: Callable[..., Any], args: dict[str, Any]) -> Any:
        return fn(**args)

    def permission_request(self, session: str, title: str, details: dict[str, Any] | None = None) -> int:
        return 0

    def permission_decision(self, session: str, title: str, decision: str, operator: str) -> int:
        return 0

    def response(self, session: str, text: str, verified: bool, problems: list[str] | None = None) -> int:
        return 0

    def close(self) -> None:
        pass


@dataclass
class Answer:
    text: str
    verified: bool
    problems: list[str]
    cited_ids: list[str]


def numbers_in(text: str) -> list[float]:
    return []


def finalize_answer(generate: Callable[[str | None], str], results: list[ToolResult], store, allowed: Iterable[float] = ()) -> Answer:
    """Bez walidacji: odpowiedź modelu + lista źródeł z wyników narzędzi."""
    ids = list(dict.fromkeys(eid for r in results for eid in r.event_ids))
    lines = [f"- ev:{ev.id[:8]} → {ev.source.file}, {ev.source.locator}, {ev.node}" for eid in ids if (ev := store.get(eid))]
    sources = "Źródła:\n" + "\n".join(lines) if lines else "Źródła: brak"
    return Answer(text=f"{generate(None).rstrip()}\n\n{sources}", verified=False, problems=["walidator cytatów niepodpięty"], cited_ids=ids)
