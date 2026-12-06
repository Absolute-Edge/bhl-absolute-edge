"""Narzędzie placówki (v2, #156): jej własny stan z karty – prąd, lodówka, zapasy z terminem i zgłoszone potrzeby."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from golab.acp.base import ToolContext, ToolError
from golab.acp.bundles import node_profile
from golab.acp.provenance import Provenance, show
from golab.planning.fuel import cite, fmt, freshness_warnings
from golab.planning.stock import SUBJECT as STOCK_SUBJECT
from golab.planning.stock import _clock, _describe, forecast_stock, stock_rows
from golab.schemas import Event, EventType, ToolResult

if TYPE_CHECKING:
    from golab.acp.tools import NoInput

STATE_SUBJECT = "stan_placowki"
NEED_SUBJECT = "potrzeba"


def _show(v: Any, now: datetime) -> str:
    if isinstance(v, bool):
        return "TAK" if v else "NIE"
    if isinstance(v, (int, float)):
        return fmt(v)
    try:
        return _clock(v, now)
    except (TypeError, ValueError):
        return str(v)


def _latest(events: list[Event], key: str | None = None) -> list[Event]:
    newest: dict[Any, Event] = {}
    for ev in events:
        newest[ev.value.get(key) if key else None] = ev
    return list(newest.values())


def facility_status(ctx: ToolContext, args: NoInput, now: datetime | None = None) -> ToolResult:
    now = now or datetime.now(UTC)
    # Pola z listy `never` (np. sprzedaż) zostają w placówce i nie są potrzebne do decyzji w kryzysie.
    never = set(node_profile(ctx).never)
    own = ctx.store.all(node=ctx.node)
    states = _latest([e for e in own if e.type == EventType.status and e.subject == STATE_SUBJECT])
    needs = _latest([e for e in own if e.type == EventType.need and e.subject == NEED_SUBJECT], key="kategoria")
    stock = forecast_stock(ctx.store, now)

    def visible(ev: Event) -> dict[str, Any]:
        return {k: v for k, v in ev.value.items() if k not in never}

    lines, ids = [], []
    for ev in states:
        shown = ", ".join(f"{k}={_show(v, now)}" for k, v in visible(ev).items() if k != "czas_pomiaru")
        when = ev.value.get("czas_pomiaru")
        lines.append(f"Stan {ctx.node}" + (f" (pomiar {_show(when, now)})" if when else "") + f": {shown or 'brak pól'} {cite(ev.id)}")
        ids.append(ev.id)
    if stock.data["zasoby"]:
        lines.append(stock.summary)
        ids += stock.event_ids
    for ev in needs:
        lines.append("Potrzeba: " + ", ".join(f"{k}={_show(x, now)}" for k, x in visible(ev).items()) + f" {cite(ev.id)}")
        ids.append(ev.id)
    if not lines:
        lines.append(f"Brak danych o stanie węzła {ctx.node}: najpierw wczytaj kartę placówki (ingest_source).")
    if warnings := freshness_warnings(ctx.store, [e.id for e in states], now):
        lines.append("Ostrzeżenia: " + "; ".join(warnings) + ".")
    return ToolResult(
        summary="\n".join(lines),
        data={"stany": [visible(e) for e in states], "zasoby": stock.data["zasoby"], "potrzeby": [visible(e) for e in needs]},
        event_ids=list(dict.fromkeys(ids)),
    )



STATE_SUBJECTS = (STATE_SUBJECT, "stan_stacji")
REGISTRY_SUBJECT = "placowka_rejestr"


def _public(ev: Event) -> dict[str, Any]:
    # Pola z „_” (np. _pochodzi_z) to ślad importu pakietu, nie dane placówki.
    return {k: v for k, v in ev.value.items() if not k.startswith("_")}


def _fields(ev: Event, now: datetime, skip: tuple[str, ...] = ()) -> str:
    return ", ".join(f"{k}={_show(v, now)}" for k, v in _public(ev).items() if k not in skip)


def _stock_line(row: dict, now: datetime) -> str:
    if row["termin_min"] is not None or "ilosc" not in row:
        return _describe(row, now)
    cites = " ".join(cite(e) for e in row["zrodla"])
    amount = f"{fmt(row['ilosc'])} {row['jm'] or ''}".rstrip()
    return f"{row['zasob']} ({row['node']}): {amount}, do kiedy wystarczy: ? – {row['brak']} {cites}"


def _pick(query: str, names: dict[str, str]) -> list[str]:
    """„Orlik”, „stacja Orlik”, „stacja-orlik” i „szpital” (z nazwy w rejestrze) wskazują węzeł po id albo nazwie."""
    key = re.sub(r"[\s_]+", "-", query.strip().lower())
    if key in names:
        return [key]
    parts = key.split("-")
    return [n for n, name in names.items() if all(p in n or p in name.lower() for p in parts)]


def _registry(own: list[Event]) -> dict[str, Event]:
    return {e.value["id"]: e for e in own if e.subject == REGISTRY_SUBJECT and e.value.get("id")}


def _no_bundle(node: str, reg: Event | None, prov: Provenance, now: datetime) -> tuple[list[str], list[str]]:
    """Placówka z rejestru bez pakietu: „?” i meldunki po złączeniu kanałów, z pochodzeniem i sprzecznymi wersjami."""
    name = f"{reg.value.get('nazwa', node)} ({node})" if reg else node
    channel = f", kanał kontaktu: {reg.value['kanal_kontaktu']}" if reg and reg.value.get("kanal_kontaktu") else ""
    lines = [f"Brak pakietu z {name}: stan ?{channel}" + (f" {cite(reg.id)}" if reg else "")]
    ids = [reg.id] if reg else []
    for f in (f for f in prov.facts() if f["jednostka"] == node):
        events = [e for e in map(prov.store.get, f["event_ids"]) if e is not None]
        if not events:
            continue
        newest = max(events, key=lambda e: (e.value.get("czas_pomiaru") or "", e.seq))
        unit = f" {f['jm']}" if f.get("jm") else ""
        head = f"Meldunek {node} (pomiar {_show(newest.value.get('czas_pomiaru'), now)}): {f['pole']}={show(f['wartosc'])}{unit}"
        if f["status"] == "sprzeczne":
            lines.append(f"{head}. {prov.conflict(newest.id)}")
            used = [w["event_id"] for w in f["wersje"]]
        else:
            used = [w["event_id"] for w in f["wersje"]] or [newest.id]
            also = f", potwierdzone kanałami: {', '.join(f['kanaly'])}" if len(f["wersje"]) > 1 else ""
            lines.append(f"{head}, {prov.words(prov.store.get(used[0]))}{also} " + " ".join(cite(i) for i in used))
        ids += used
    return lines, ids


def municipality_status(ctx: ToolContext, args: Any, now: datetime | None = None) -> ToolResult:
    """Gmina: ostatni stan placówek z pakietów – prąd, paliwo stacji, zapasy z ilością i terminem, potrzeby.

    Placówka z rejestru gminy bez pakietu dostaje „?” i meldunki z radia/telefonu zamiast błędu.
    """
    now = now or datetime.now(UTC)
    every = ctx.store.all()
    events = [e for e in every if e.node != ctx.node]
    own = [e for e in every if e.node == ctx.node]
    registry = _registry(own)
    nodes = sorted({e.node for e in events if e.subject in (*STATE_SUBJECTS, STOCK_SUBJECT, NEED_SUBJECT)})
    names = {n: str(registry[n].value.get("nazwa", "")) if n in registry else "" for n in sorted({*nodes, *registry} - {ctx.node})}
    chosen = _pick(args.node, names) if args.node else nodes
    if not chosen:
        raise ToolError(f"Nie znam placówki „{args.node}”. Placówki gminy: {', '.join(names) or 'brak'}.")
    rows = [r for r in stock_rows(ctx.store, now)[0] if r["node"] in chosen]
    prov = Provenance(ctx.store)
    lines, ids, state_ids = [], [], []
    for node in chosen:
        if node not in nodes:
            more, more_ids = _no_bundle(node, registry.get(node), prov, now)
            lines += more
            ids += more_ids
            continue
        mine = [e for e in events if e.node == node]
        newest = {e.subject: e for e in mine if e.type == EventType.status and e.subject in STATE_SUBJECTS}
        for ev in newest.values():
            when = ev.value.get("czas_pomiaru")
            stamp = f" (pomiar {_show(when, now)})" if when else ""
            label = f"{names[node]} ({node})" if names.get(node) else node
            lines.append(f"Stan {label}{stamp}: {_fields(ev, now, ('czas_pomiaru',))}; {prov.words(ev)} {cite(ev.id)}")
            state_ids.append(ev.id)
        for row in (r for r in rows if r["node"] == node):
            lines.append(_stock_line(row, now))
            ids += row["zrodla"]
        for ev in _latest([e for e in mine if e.type == EventType.need and e.subject == NEED_SUBJECT], key="kategoria"):
            lines.append(f"Potrzeba {node}: {_fields(ev, now)} {cite(ev.id)}")
            ids.append(ev.id)
    if not lines:
        lines.append("Brak danych o placówkach: najpierw zaimportuj ich pakiety (import_bundle).")
    if warnings := freshness_warnings(ctx.store, state_ids, now):
        lines.append("Ostrzeżenia: " + "; ".join(warnings) + ".")
    return ToolResult(summary="\n".join(lines), data={"placowki": chosen}, event_ids=list(dict.fromkeys(state_ids + ids)))
