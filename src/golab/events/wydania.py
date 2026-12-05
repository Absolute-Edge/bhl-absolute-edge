"""Wydania z planu operacyjnego: co wyjechało, co dotarło i na czyje polecenie."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from uuid import uuid4

from golab.events.backup import auto_backup
from golab.events.ledger import _fmt, _latest_plan
from golab.events.store import EventStore
from golab.schemas import Event, EventType, Source, ToolResult

PLAN_SUBJECT = "plan_operacyjny"
SUBJECT = "wydanie"
SOURCE_FILE = "src/golab/events/wydania.py"


def _u(x: float, jm: str | None) -> str:
    return f"{_fmt(x)} {jm}" if jm else _fmt(x)


def _record(
    store: EventStore, type: EventType, plan_id: str, zasob: str, do: str, ilosc: float, operator: str, pojazd: str | None,
    od: str | None = None,
) -> Event:
    if not operator or not operator.strip():
        raise ValueError("Wydanie wymaga operatora, który je zlecił")
    if isinstance(ilosc, bool) or not isinstance(ilosc, (int, float)) or not ilosc > 0:
        raise ValueError(f"Ilość musi być liczbą większą od zera, podano {ilosc!r}")
    plan_event = _latest_plan(store, plan_id, PLAN_SUBJECT)
    if plan_event is None:
        raise ValueError(f"Nieznany plan {plan_id} – wydanie wymaga zatwierdzonego planu")
    status = plan_event.value["status"]
    if status != "approved":
        raise ValueError(f"Plan {plan_id} ma status {status} – wydanie wymaga zatwierdzonego planu")
    items = [
        p
        for p in plan_event.value.get("przydzialy", [])
        if p.get("zasob") == zasob and p.get("do") == do and (od is None or p.get("od") == od)
    ]
    if not items:
        where = f"{zasob} {od} → {do}" if od is not None else f"{zasob} → {do}"
        raise ValueError(f"{where} nie ma w planie {plan_id}")
    if od is None and len({p.get("od") for p in items}) > 1:
        zrodla = ", ".join(sorted(str(p.get("od")) for p in items))
        raise ValueError(f"{zasob} → {do} jedzie w planie {plan_id} z kilku miejsc ({zrodla}) – podaj od")
    przydzial = items[0]
    name = "record_dispatch" if type == EventType.dispatch else "record_handover"
    value = {
        "plan_id": plan_id,
        "plan_event_id": plan_event.id,
        "zasob": zasob,
        "od": od if od is not None else przydzial.get("od"),
        "do": do,
        "ilosc": float(ilosc),
        "jm": przydzial.get("jm"),
        "operator": operator,
        "pojazd": pojazd,
        "czas": datetime.now(UTC).isoformat(),
        # jak w tankowaniu: dwa identyczne wydania w tej samej chwili nie mogą się zlać
        "wydanie_id": uuid4().hex,
    }
    auto_backup(store, name)
    return store.new_event(
        type, SUBJECT, value, Source(file=SOURCE_FILE, locator=f"{name}:{plan_event.id}"), operator
    )


def record_dispatch(
    store: EventStore, plan_id: str, zasob: str, do: str, ilosc: float, operator: str, pojazd: str | None = None,
    od: str | None = None,
) -> Event:
    return _record(store, EventType.dispatch, plan_id, zasob, do, ilosc, operator, pojazd, od)


def record_handover(
    store: EventStore, plan_id: str, zasob: str, do: str, ilosc: float, operator: str, pojazd: str | None = None,
    od: str | None = None,
) -> Event:
    return _record(store, EventType.delivery, plan_id, zasob, do, ilosc, operator, pojazd, od)


def _wydania(store: EventStore) -> list[Event]:
    return sorted(store.all(subject=SUBJECT), key=lambda e: e.value["czas"])


def in_field(store: EventStore) -> list[dict]:
    groups: dict[tuple[str, str, str], list[Event]] = defaultdict(list)
    for e in _wydania(store):
        groups[(e.value["plan_id"], e.value["zasob"], e.value["do"])].append(e)
    entries = []
    for (plan, zasob, do), events in groups.items():
        wyjazdy = [e for e in events if e.type == EventType.dispatch]
        if not wyjazdy:
            continue
        wyjechalo = sum(e.value["ilosc"] for e in wyjazdy)
        dostarczono = sum(e.value["ilosc"] for e in events if e.type == EventType.delivery)
        remaining = round(wyjechalo - dostarczono, 2)
        if remaining <= 0:
            continue
        entries.append(
            {
                "plan": plan,
                "zasob": zasob,
                "do": do,
                "ilosc": remaining,
                "jm": wyjazdy[0].value["jm"],
                "pojazd": wyjazdy[-1].value["pojazd"],
                "wyjazd": wyjazdy[0].value["czas"],
                "event_ids": [e.id for e in events],
            }
        )
    return sorted(entries, key=lambda x: x["wyjazd"])


def issue_ledger(store: EventStore) -> ToolResult:
    events = _wydania(store)
    if not events:
        return ToolResult(
            summary="Brak wydań w ewidencji.",
            data={"wydania": [], "pozycje": [], "w_terenie": [], "ostrzezenia": []},
            event_ids=[],
        )
    rows = [
        {
            "czas": e.value["czas"],
            "typ": "wyjazd" if e.type == EventType.dispatch else "dostawa",
            "zasob": e.value["zasob"],
            "od": e.value.get("od"),
            "do": e.value["do"],
            "ilosc": e.value["ilosc"],
            "jm": e.value["jm"],
            "zlecil": e.value["operator"],
            "pojazd": e.value["pojazd"],
            "plan": e.value["plan_id"],
            "event_id": e.id,
        }
        for e in events
    ]
    plan_event_ids = list(dict.fromkeys(e.value["plan_event_id"] for e in events))

    # Plan jest źródłem zaplanowanych ilości; pozycja bez wydania też ma się pojawić (0 wyjechało).
    planned: dict[tuple[str, str, str], float] = defaultdict(float)
    jm: dict[tuple[str, str, str], str | None] = {}
    for pid in plan_event_ids:
        pe = store.get(pid)
        if pe is None:
            continue
        for p in pe.value.get("przydzialy", []):
            key = (pe.value["id"], p["zasob"], p["do"])
            planned[key] += p["ilosc"]
            jm.setdefault(key, p.get("jm"))
    wyjechalo: dict[tuple[str, str, str], float] = defaultdict(float)
    dostarczono: dict[tuple[str, str, str], float] = defaultdict(float)
    for e in events:
        key = (e.value["plan_id"], e.value["zasob"], e.value["do"])
        (wyjechalo if e.type == EventType.dispatch else dostarczono)[key] += e.value["ilosc"]
        jm.setdefault(key, e.value["jm"])

    keys = dict.fromkeys([*planned, *wyjechalo, *dostarczono])
    pozycje = [
        {
            "plan": pid,
            "zasob": zasob,
            "do": do,
            "jm": jm.get((pid, zasob, do)),
            "zaplanowane": round(planned.get((pid, zasob, do), 0.0), 2),
            "wyjechalo": round(wyjechalo.get((pid, zasob, do), 0.0), 2),
            "dostarczono": round(dostarczono.get((pid, zasob, do), 0.0), 2),
        }
        for pid, zasob, do in keys
    ]
    warnings = [
        f"{p['zasob']} → {p['do']}: dostarczono {_u(p['dostarczono'], p['jm'])}, plan {_u(p['zaplanowane'], p['jm'])}"
        for p in pozycje
        if p["dostarczono"] > p["zaplanowane"]
    ]
    in_terenie = in_field(store)

    lines = [f"Ewidencja wydań (liczba: {len(rows)})."]
    lines += [
        f"- {p['zasob']} → {p['do']}: wyjechało {_fmt(p['wyjechalo'])}/{_fmt(p['zaplanowane'])}"
        f"{' ' + p['jm'] if p['jm'] else ''}, dostarczono {_u(p['dostarczono'], p['jm'])}"
        for p in pozycje
    ]
    if in_terenie:
        lines += ["W terenie:"] + [
            f"- {w['zasob']} → {w['do']}: {_u(w['ilosc'], w['jm'])} ({w['pojazd'] or 'bez pojazdu'})" for w in in_terenie
        ]
    if warnings:
        lines += ["Przekroczenia planu:"] + [f"⚠ {w}" for w in warnings]

    return ToolResult(
        summary="\n".join(lines),
        data={"wydania": rows, "pozycje": pozycje, "w_terenie": in_terenie, "ostrzezenia": warnings},
        event_ids=list(dict.fromkeys([e.id for e in events] + plan_event_ids)),
    )
