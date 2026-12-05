"""Plan paliwowy: agregat mobilny zasila stację, kolejka tankowania agregatów krytycznych.

Prosty, deterministyczny algorytm zachłanny (OR-Tools to P1). Te same zdarzenia dają ten sam plan
i to samo id, więc ponowne wywołanie nie dubluje zdarzenia planu. Decyzję podejmuje człowiek:
`approve_plan`/`reject_plan` woła się dopiero po `session/request_permission` (#14).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

from golab.planning.fuel import (
    critical_forecast,
    find_blocked_resources,
    fmt,
    freshness_warnings,
    in_future,
    load_generators,
    measurement_ids,
)
from golab.schemas import BlockedResource, Event, EventType, FuelingSlot, Generator, Plan, PowerAssignment, Source, ToolResult

SUBJECT = "plan_paliwowy"
PLAN_SOURCE_FILE = "src/golab/planning/plan.py"
# Agregaty w MVP pracują na oleju napędowym, więc kolejkę pokrywa ON ze stacji.
QUEUE_FUEL = "on"

NO_CONNECTOR = "stacja bez przyłącza – potrzebny elektryk/agregat z rozdzielnią"
QUEUE_NEEDS_POWER = "kolejka tankowania wykonalna dopiero po zasileniu dystrybutora"


def _pick_station(blocked: list[BlockedResource]) -> BlockedResource:
    """Przy kilku stacjach: najpierw z przyłączem, potem najwięcej paliwa do kolejki, potem nazwa."""
    return min(blocked, key=lambda b: (not b.przylacze_agregatu, -b.fuel.get(QUEUE_FUEL, 0.0), b.node))


def _pick_power(station: BlockedResource, generators: list[Generator], hours: float, warnings: list[str]) -> tuple[PowerAssignment | None, Generator | None]:
    if not station.przylacze_agregatu:
        warnings.append(NO_CONNECTOR)
        return None, None
    if station.moc_przylacza_kw is None:
        warnings.append(f"nieznana moc przyłącza {station.node} – nie da się dobrać agregatu")
        return None, None

    mobile = [g for g in generators if g.mobilny and not g.krytyczny]
    strong = [g for g in mobile if g.moc_kw >= station.moc_przylacza_kw]
    if not strong:
        warnings.append(f"brak agregatu mobilnego o mocy ≥ {fmt(station.moc_przylacza_kw)} kW dla {station.node}")
        return None, None

    fueled = []
    for g in strong:
        need = g.spalanie_l_h * hours
        if g.spalanie_l_h <= 0:
            warnings.append(f"{g.id}: brak danych o spalaniu, nie można zaplanować zasilania")
        elif g.paliwo_litry < need:
            warnings.append(f"{g.id}: ma {fmt(g.paliwo_litry)} l, a na {fmt(hours)} h potrzeba {fmt(need)} l")
        else:
            fueled.append(g)
    if not fueled:
        return None, None

    g = min(fueled, key=lambda g: (g.moc_kw, g.id))
    return PowerAssignment(generator_id=g.id, to_node=station.node, hours=hours, fuel_needed_l=round(g.spalanie_l_h * hours, 2)), g


def _build_queue(store, station: BlockedResource, warnings: list[str]) -> list[FuelingSlot]:
    rows, forecast_warnings, sources = critical_forecast(store)
    warnings.extend(forecast_warnings)
    available = station.fuel.get(QUEUE_FUEL, 0.0)
    remaining = available
    queue: list[FuelingSlot] = []
    cut: list[str] = []
    for g, hours_left in rows:
        wanted = round(g.pojemnosc_zbiornika_l - g.paliwo_litry, 2)
        if wanted <= 0:
            continue
        liters = round(min(wanted, remaining), 2)
        if liters <= 0:
            cut.append(g.id)
            continue
        if liters < wanted:
            cut.append(f"{g.id} (tylko {fmt(liters)} z {fmt(wanted)} l)")
        remaining = round(remaining - liters, 2)
        queue.append(
            FuelingSlot(order=len(queue) + 1, generator_id=g.id, obiekt=g.obiekt, hours_left=hours_left, liters=liters, event_ids=sources[g.id])
        )
    if cut:
        warnings.append(f"na stacji {station.node} jest tylko {fmt(available)} l {QUEUE_FUEL.upper()} – obcięto koniec kolejki: {', '.join(cut)}")
    return queue


def _plan_id(power: PowerAssignment | None, queue: list[FuelingSlot], warnings: list[str], sources: list[str]) -> str:
    payload = json.dumps(
        {
            "power": power.model_dump() if power else None,
            "queue": [s.model_dump() for s in queue],
            "warnings": warnings,
            "sources": sources,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return "PLAN-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _compute_plan(store, hours: float) -> Plan:
    warnings: list[str] = []
    blocked = find_blocked_resources(store, warnings)
    if not blocked:
        warnings.append("Brak zablokowanego paliwa w znanych stanach stacji – nie ma czego planować")
        return Plan(id=_plan_id(None, [], warnings, []), status="proposed", power=None, queue=[], warnings=warnings, source_event_ids=[])

    station = _pick_station(blocked)
    power, power_gen = _pick_power(station, load_generators(store), hours, warnings)
    queue = _build_queue(store, station, warnings)
    if power is None and queue:
        warnings.append(QUEUE_NEEDS_POWER)

    # Ta sama pominięta dostawa wychodzi i przy stacji, i przy prognozie: jedno ostrzeżenie wystarczy.
    warnings[:] = list(dict.fromkeys(warnings))
    sources = list(station.event_ids)
    if power_gen is not None:
        sources.append(power_gen.event_id)
    for slot in queue:
        sources.extend(eid for eid in slot.event_ids if eid not in sources)

    return Plan(
        id=_plan_id(power, queue, warnings, sources),
        status="proposed",
        power=power,
        queue=queue,
        warnings=warnings,
        source_event_ids=sources,
    )


def _plan_source(plan_id: str, action: str) -> Source:
    return Source(file=PLAN_SOURCE_FILE, locator=f"{action}:{plan_id}")


def _after_decisions(store, plan: Plan) -> Plan:
    """Plan o tej treści w jego aktualnym stanie.

    Id to hash treści, więc po odrzuceniu przeliczenie dałoby ten sam, już odrzucony plan i scenariusz by stanął.
    Odrzucony plan dostaje następcę o id z hashem decyzji (kolejne odrzucenia tworzą łańcuch). Zatwierdzony
    zostaje sobą: tej samej treści nie wolno podsunąć do zatwierdzenia drugi raz, bo agregaty zatankowano by dwa razy.
    """
    plan_id = plan.id
    while (found := load_plan(store, plan_id)) is not None:
        current, event = found
        if current.status != "rejected":
            return current
        plan_id = "PLAN-" + hashlib.sha256(f"{plan.id}|po:{event.id}".encode()).hexdigest()[:12]
    return plan.model_copy(update={"id": plan_id})


def propose_fuel_plan(store, hours: float = 2.0) -> Plan:
    """Liczy plan i zapisuje go jako zdarzenie plan/plan_paliwowy ze statusem `proposed`.

    Gdy plan o tej treści jest już zatwierdzony, zwraca go ze statusem `approved` i niczego nie zapisuje.
    """
    plan = _after_decisions(store, _compute_plan(store, hours))
    if plan.status == "proposed":
        store.new_event(EventType.plan, SUBJECT, plan.model_dump(mode="json"), _plan_source(plan.id, "propose_fuel_plan"), "propose_fuel_plan")
    return plan


def load_plan(store, plan_id: str) -> tuple[Plan, Event] | None:
    """Najnowszy stan planu (proposed/approved/rejected) i zdarzenie, z którego pochodzi.

    Plany i decyzje są tylko własne (#76 K1): plan „approved” z pakietu innego węzła niczego tu nie zatwierdza,
    a zdarzenie z czasem z przyszłości nie wygrywa z prawdziwą decyzją.
    """
    events = [
        e
        for e in store.all(type=EventType.plan, subject=SUBJECT)
        if e.value.get("id") == plan_id and e.node == store.node and not in_future(e.ts)
    ]
    if not events:
        return None
    latest = max(events, key=lambda e: (e.ts, e.seq, e.value.get("status") != "proposed"))
    fields = {k: v for k, v in latest.value.items() if k in Plan.model_fields}
    return Plan.model_validate(fields), latest


def _decide(store, plan_id: str, status: str, operator: str, extra: dict) -> Event:
    found = load_plan(store, plan_id)
    if found is None:
        raise ValueError(f"nieznany plan {plan_id}")
    plan, event = found
    if plan.status != "proposed":
        raise ValueError(f"plan {plan_id} ma już status {plan.status}, nie można go zmienić")
    value = {**plan.model_dump(mode="json"), "status": status, "operator": operator, "decyzja_dla": event.id, **extra}
    return store.new_event(EventType.plan, SUBJECT, value, _plan_source(plan_id, f"{status}_plan"), operator)


def approve_plan(store, plan_id: str, operator: str) -> Event:
    """Zapisuje zatwierdzenie planu. Wołać dopiero po zgodzie operatora (request_permission)."""
    return _decide(store, plan_id, "approved", operator, {})


def reject_plan(store, plan_id: str, operator: str, reason: str | None = None) -> Event:
    """Zapisuje odrzucenie planu przez operatora."""
    return _decide(store, plan_id, "rejected", operator, {"powod": reason} if reason else {})


def describe_plan(plan: Plan) -> str:
    """Czytelny opis planu, np. do okna `request_permission`."""
    lines = [f"Plan {plan.id} ({plan.status})"]
    if plan.power:
        p = plan.power
        lines.append(f"Zasilanie: {p.generator_id} → {p.to_node} na {fmt(p.hours)} h, zużyje {fmt(p.fuel_needed_l)} l z własnego zbiornika")
    else:
        lines.append("Zasilanie: brak (patrz ostrzeżenia)")
    if plan.queue:
        lines.append("Kolejka tankowania (najpierw te, którym paliwo skończy się najszybciej):")
        lines += [f"  {s.order}. {s.generator_id} ({s.obiekt}): paliwa na {fmt(s.hours_left)} h, zatankować {fmt(s.liters)} l" for s in plan.queue]
        lines.append(f"Razem z dystrybutora: {fmt(sum(s.liters for s in plan.queue))} l")
    if plan.warnings:
        lines.append("Ostrzeżenia:")
        lines += [f"  ⚠ {w}" for w in plan.warnings]
    return "\n".join(lines)


def fuel_plan_report(store, hours: float = 2.0, now: datetime | None = None) -> ToolResult:
    """Narzędzie agenta: proponuje plan, zapisuje go i zwraca opis z ostrzeżeniem o świeżości danych."""
    # Status i zdarzenie z dziennika, nie ze świeżo policzonego planu: po zatwierdzeniu raport ma mówić „approved”.
    plan, plan_event = load_plan(store, propose_fuel_plan(store, hours).id)
    # Świeżość stanu stacji, agregatu zasilającego i każdego agregatu z kolejki (z ostatniego pomiaru, nie z tankowania).
    in_queue = {eid for slot in plan.queue for eid in slot.event_ids}
    measured = measurement_ids(store, [eid for eid in plan.source_event_ids if eid not in in_queue])
    for slot in plan.queue:
        measured += measurement_ids(store, slot.event_ids)
    stale = freshness_warnings(store, measured, now)
    summary = describe_plan(plan)
    if stale:
        summary += "\nŚwieżość danych:\n" + "\n".join(f"  ⚠ {w}" for w in stale)
    return ToolResult(
        summary=summary,
        data={"plan": plan.model_dump(mode="json"), "plan_event_id": plan_event.id, "freshness_warnings": stale},
        event_ids=[plan_event.id, *plan.source_event_ids],
    )
