"""Ewidencja tankowań: kto ile zatankował, na czyje polecenie i według którego planu."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from uuid import uuid4

from golab.events.backup import auto_backup
from golab.events.store import EventStore
from golab.schemas import Event, EventType, Source, ToolResult

PLAN_SUBJECT = "plan_paliwowy"
SUBJECT = "tankowanie"
SOURCE_FILE = "src/golab/events/ledger.py"


def _latest_plan(store: EventStore, plan_id: str, subject: str = PLAN_SUBJECT) -> Event | None:
    # Tylko plany własnego węzła: obcy plan "approved" nie może otworzyć tankowania (#76).
    events = [
        e
        for e in store.all(node=store.node, type=EventType.plan, subject=subject)
        if e.value.get("id") == plan_id
    ]
    # Ta sama reguła co load_plan z #12: przy równym czasie decyzja wygrywa z propozycją.
    return max(events, key=lambda e: (e.ts, e.seq, e.value.get("status") != "proposed"), default=None)


def _fmt(x: float) -> str:
    return f"{round(x, 2):g}"


def record_delivery(
    store: EventStore, plan_id: str, generator_id: str, liters: float, operator: str, kierowca: str | None = None
) -> Event:
    if not operator or not operator.strip():
        raise ValueError("Tankowanie wymaga operatora, który je zlecił")
    if isinstance(liters, bool) or not isinstance(liters, (int, float)) or not liters > 0:
        raise ValueError(f"Litry muszą być liczbą większą od zera, podano {liters!r}")
    plan_event = _latest_plan(store, plan_id)
    if plan_event is None:
        raise ValueError(f"Nieznany plan {plan_id} – tankowanie wymaga zatwierdzonego planu")
    status = plan_event.value["status"]
    if status != "approved":
        raise ValueError(f"Plan {plan_id} ma status {status} – tankowanie wymaga zatwierdzonego planu")
    if generator_id not in [s["generator_id"] for s in plan_event.value.get("queue", [])]:
        raise ValueError(f"Agregatu {generator_id} nie ma w kolejce planu {plan_id}")
    value = {
        "plan_id": plan_id,
        "plan_event_id": plan_event.id,
        "generator_id": generator_id,
        "liters": float(liters),
        "operator": operator,
        "kierowca": kierowca,
        "stacja": (plan_event.value.get("power") or {}).get("to_node"),
        "czas": datetime.now(UTC).isoformat(),
        # id zdarzenia nie zawiera ts, a zegar bywa za gruby (Windows ~15 ms): bez tego dwa identyczne tankowania zlałyby się w jedno
        "tankowanie_id": uuid4().hex,
    }
    auto_backup(store, "record_delivery")
    return store.new_event(
        EventType.delivery,
        SUBJECT,
        value,
        Source(file=SOURCE_FILE, locator=f"record_delivery:{plan_event.id}"),
        operator,
    )


def fuel_ledger(store: EventStore) -> ToolResult:
    deliveries = sorted(store.all(type=EventType.delivery, subject=SUBJECT), key=lambda e: e.value["czas"])
    if not deliveries:
        return ToolResult(
            summary="Brak tankowań w ewidencji.",
            data={"tankowania": [], "agregaty": [], "razem_wydane_l": 0.0, "razem_zaplanowane_l": 0.0, "ostrzezenia": []},
            event_ids=[],
        )
    rows = [
        {
            "czas": e.value["czas"],
            "agregat": e.value["generator_id"],
            "litry": e.value["liters"],
            "zlecil": e.value["operator"],
            "kierowca": e.value["kierowca"],
            "stacja": e.value["stacja"],
            "plan": e.value["plan_id"],
            "event_id": e.id,
        }
        for e in deliveries
    ]
    plan_event_ids = list(dict.fromkeys(e.value["plan_event_id"] for e in deliveries))

    planned: dict[tuple[str, str], float] = defaultdict(float)
    for pid in plan_event_ids:
        pe = store.get(pid)
        if pe is None:
            continue
        for slot in pe.value.get("queue", []):
            planned[(pe.value["id"], slot["generator_id"])] += slot["liters"]
    spent: dict[tuple[str, str], float] = defaultdict(float)
    for e in deliveries:
        spent[(e.value["plan_id"], e.value["generator_id"])] += e.value["liters"]

    agregaty = [
        {
            "plan": pid,
            "agregat": gid,
            "zaplanowane_l": planned[(pid, gid)],
            "wydane_l": spent[(pid, gid)],
            "roznica_l": round(spent[(pid, gid)] - planned[(pid, gid)], 2),
        }
        for pid, gid in dict.fromkeys([*planned, *spent])
    ]
    warnings = [
        f"{a['agregat']}: wydano {_fmt(a['wydane_l'])} l, plan {_fmt(a['zaplanowane_l'])} l "
        f"(+{_fmt(a['wydane_l'] - a['zaplanowane_l'])} l)"
        for a in agregaty
        if a["wydane_l"] > a["zaplanowane_l"]
    ]
    total_spent = round(sum(spent.values()), 2)
    total_planned = round(sum(planned.values()), 2)

    lines = [f"Ewidencja tankowań (liczba: {len(rows)}): razem {_fmt(total_spent)} l (plan: {_fmt(total_planned)} l)."]
    lines += [f"- {a['agregat']}: {_fmt(a['wydane_l'])}/{_fmt(a['zaplanowane_l'])} l" for a in agregaty]
    if warnings:
        lines += ["Przekroczenia planu:"] + [f"⚠ {w}" for w in warnings]

    return ToolResult(
        summary="\n".join(lines),
        data={
            "tankowania": rows,
            "agregaty": agregaty,
            "razem_wydane_l": total_spent,
            "razem_zaplanowane_l": total_planned,
            "ostrzezenia": warnings,
        },
        event_ids=[e.id for e in deliveries] + plan_event_ids,
    )
