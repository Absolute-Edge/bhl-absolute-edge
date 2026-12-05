"""Narzędzie placówki (v2, #156): jej własny stan z karty – prąd, lodówka, zapasy z terminem i zgłoszone potrzeby."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from golab.acp.base import ToolContext
from golab.acp.bundles import node_profile
from golab.planning.fuel import cite, fmt, freshness_warnings
from golab.planning.stock import _clock, forecast_stock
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
