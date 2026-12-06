"""Narzędzie gminy zaproponuj_trase_patrolu (#184): kurs patrolu po pakiety z patrol_preview, zapis dopiero po zgodzie operatora."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

from golab.acp.base import Approval, ToolContext, ToolError
from golab.events.backup import auto_backup
from golab.logistics.plan import patrol_preview
from golab.logistics.routes import _card_lines
from golab.planning.fuel import cite
from golab.schemas import EventType, Source, ToolResult

ROUTE_SUBJECT = "trasa_patrolu"
ROUTE_SOURCE_FILE = "src/golab/acp/patrol.py"


def _route_id(trasy: list[dict], event_ids: list[str]) -> str:
    # Bez godzin: ten sam kurs policzony minutę później ma to samo id, jak plan operacyjny.
    core = [[t["pojazd"], [s["node"] for s in t["przystanki"]]] for t in trasy], event_ids
    return "PATROL-" + hashlib.sha256(json.dumps(core, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def _card(data: dict, now: datetime) -> list[str]:
    lines = [line for t in data["trasy"] for line in _card_lines(t, now)]
    lines += [f"- pominięte {p['node']}: {p['powod']}" for p in data["pominiete"]]
    return lines + [f"⚠ {w}" for w in data["ostrzezenia"]]


def propose_patrol_route(ctx: ToolContext, args, now: datetime | None = None) -> Approval:
    now = (now or datetime.now()).astimezone()
    preview = patrol_preview(ctx.store, now)
    data = preview.data
    if not data["trasy"]:
        raise ToolError(f"Nie ma trasy patrolu do zatwierdzenia: {preview.summary}.")
    route_id = _route_id(data["trasy"], preview.event_ids)
    card = _card(data, now)
    text = "\n".join([f"Trasa patrolu po pakiety {route_id}:", *card])

    def allow() -> ToolResult:
        auto_backup(ctx.store, "zaproponuj_trase_patrolu")
        value = {"id": route_id, "status": "approved", "operator": ctx.operator, "zatwierdzono": now.isoformat(), **data,
                 "zrodla": [f"ev:{i[:8]}" for i in preview.event_ids], "event_ids": preview.event_ids}
        ev = ctx.store.new_event(EventType.plan, ROUTE_SUBJECT, value,
                                 Source(file=ROUTE_SOURCE_FILE, locator=f"approve:{route_id}"), ctx.operator)
        return ToolResult(
            summary="\n".join([f"Trasa patrolu {route_id} zatwierdzona przez {ctx.operator} {cite(ev.id)}. Patrol może jechać:", *card]),
            data={"route_id": route_id, "status": "approved", "event_id": ev.id},
            event_ids=[ev.id, *preview.event_ids],
        )

    def reject() -> ToolResult:
        return ToolResult(
            summary=f"Trasa patrolu {route_id} odrzucona przez {ctx.operator}. Nic nie zapisano i patrol nie dostał kursu. "
            "Możesz poprosić o trasę ponownie po nowych meldunkach.",
            data={"route_id": route_id, "status": "rejected"},
            event_ids=[],
        )

    return Approval(
        title=f"Wysłać patrol po pakiety ({route_id})?",
        text=text,
        details={"route_id": route_id, "patrole": [t["pojazd"] for t in data["trasy"]],
                 "przystanki": [s["node"] for t in data["trasy"] for s in t["przystanki"]]},
        on_allow=allow,
        on_reject=reject,
        allow_label="Wyślij patrol",
        reject_label="Nie wysyłaj",
    )
