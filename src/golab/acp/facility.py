"""Narzędzie placówki (v2, #156): jej własny stan z karty – prąd, lodówka, zapasy z terminem i zgłoszone potrzeby."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from golab.acp.base import ToolContext, ToolError
from golab.acp.bundles import node_profile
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


def _pick(query: str, nodes: list[str]) -> list[str]:
    """„Orlik”, „stacja Orlik” i „stacja-orlik” wskazują ten sam węzeł."""
    key = re.sub(r"[\s_]+", "-", query.strip().lower())
    if key in nodes:
        return [key]
    return [n for n in nodes if all(part in n for part in key.split("-"))]


def municipality_status(ctx: ToolContext, args: Any, now: datetime | None = None) -> ToolResult:
    """Gmina: ostatni stan placówek z pakietów – prąd, paliwo stacji, zapasy z ilością i terminem, potrzeby."""
    now = now or datetime.now(UTC)
    events = [e for e in ctx.store.all() if e.node != ctx.node]
    nodes = sorted({e.node for e in events if e.subject in (*STATE_SUBJECTS, STOCK_SUBJECT, NEED_SUBJECT)})
    chosen = _pick(args.node, nodes) if args.node else nodes
    if not chosen:
        raise ToolError(f"Nie znam placówki „{args.node}”. Placówki z pakietów: {', '.join(nodes) or 'brak'}.")
    rows = [r for r in stock_rows(ctx.store, now)[0] if r["node"] in chosen]
    lines, ids, state_ids = [], [], []
    for node in chosen:
        own = [e for e in events if e.node == node]
        newest = {e.subject: e for e in own if e.type == EventType.status and e.subject in STATE_SUBJECTS}
        for ev in newest.values():
            when = ev.value.get("czas_pomiaru")
            stamp = f" (pomiar {_show(when, now)})" if when else ""
            lines.append(f"Stan {node}{stamp}: {_fields(ev, now, ('czas_pomiaru',))} {cite(ev.id)}")
            state_ids.append(ev.id)
        for row in (r for r in rows if r["node"] == node):
            lines.append(_stock_line(row, now))
            ids += row["zrodla"]
        for ev in _latest([e for e in own if e.type == EventType.need and e.subject == NEED_SUBJECT], key="kategoria"):
            lines.append(f"Potrzeba {node}: {_fields(ev, now)} {cite(ev.id)}")
            ids.append(ev.id)
    if not lines:
        lines.append(f"Brak danych o placówkach {', '.join(chosen)}: najpierw zaimportuj ich pakiety (import_bundle).")
    if warnings := freshness_warnings(ctx.store, state_ids, now):
        lines.append("Ostrzeżenia: " + "; ".join(warnings) + ".")
    return ToolResult(summary="\n".join(lines), data={"placowki": chosen}, event_ids=list(dict.fromkeys(state_ids + ids)))
