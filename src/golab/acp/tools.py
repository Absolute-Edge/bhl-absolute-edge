"""Rejestr narzędzi agenta: nazwa, opis, model wejścia (Pydantic → JSON Schema) i funkcja zwracająca ToolResult."""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from golab.acp.base import GMINA, Approval, ToolContext, ToolError, inside_root
from golab.acp.bundles import export_tool, import_tool, node_profile, preview_tool
from golab.audit.blackbox import audit_log
from golab.events.backup import auto_backup
from golab.events.ledger import fuel_ledger, record_delivery
from golab.ingest.excel import ingest_source
from golab.planning.fuel import blocked_resources_report, forecast_generators
from golab.planning.plan import (
    SUBJECT as PLAN_SUBJECT,
)
from golab.planning.plan import (
    approve_plan,
    describe_plan,
    fuel_plan_report,
    load_plan,
    reject_plan,
)
from golab.schemas import Event, EventType, ToolResult

log = logging.getLogger("golab.acp.tools")

DEFAULT_SOURCES = {GMINA: "data/gmina/agregaty.xlsx"}
DEFAULT_STATION_SOURCE = "data/{slug}/stany.xlsx"


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input: type[BaseModel]
    run: Callable[[ToolContext, Any], ToolResult | Approval]
    kind: str = "other"

    def schema(self) -> dict[str, Any]:
        params = self.input.model_json_schema()
        params.pop("title", None)
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": params}}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_In):
    pass


class SourceInput(_In):
    path: str | None = Field(None, description="Ścieżka do pliku Excel względem katalogu projektu; puste = plik tego węzła")


class BundleInput(_In):
    path: str | None = Field(None, description="Ścieżka do pliku .golab; puste = najnowszy pakiet z var/inbox lub var/outbox")



class AuditInput(_In):
    n: int = Field(20, ge=1, le=50, description="Ile ostatnich wpisów pokazać")


class SourceRefInput(_In):
    ref: str = Field(description="Id zdarzenia z cytatu (np. 276c154d z [ev:276c154d]) albo liczba z odpowiedzi (np. 8000)")


class PlanInput(_In):
    hours: float = Field(
        2.0, gt=0, le=24, description="Na ile godzin zasilić dystrybutor stacji. Pomiń, chyba że operator podał liczbę godzin."
    )


class PlanIdInput(_In):
    plan_id: str | None = Field(None, description="Id planu z wyniku propose_fuel_plan; puste = ostatni zaproponowany plan")


class DeliveryInput(_In):
    plan_id: str | None = Field(None, description="Id zatwierdzonego planu; puste = ostatni zatwierdzony plan")
    generator_id: str = Field(description="Id agregatu z kolejki planu, np. AGR-P3")
    liters: float = Field(gt=0, description="Zatankowane litry")
    kierowca: str | None = Field(None, description="Kto fizycznie tankował (opcjonalnie)")


def own_source(node: str) -> str:
    """Excel tego węzła, względem katalogu projektu."""
    return DEFAULT_SOURCES.get(node) or DEFAULT_STATION_SOURCE.format(slug=node.replace("-", "_"))


def _event_result(summary: str, event: Event) -> ToolResult:
    return ToolResult(summary=summary, data={"event_id": event.id, "value": event.value}, event_ids=[event.id])


def _ingest(ctx: ToolContext, args: SourceInput) -> ToolResult:
    return ingest_source(ctx.store, inside_root(ctx, args.path or own_source(ctx.node)), root=ctx.root)


# Model przepisywał id z przykładu w opisie albo zmyślał je, gdy nie było go w historii rozmowy,
# więc domyślnie bierzemy plan wskazany przez dziennik; operator i tak widzi go w oknie zgody.
def _latest_plan(ctx: ToolContext, status: str) -> str:
    own = ctx.store.all(type=EventType.plan, subject=PLAN_SUBJECT, node=ctx.node)
    ids = dict.fromkeys(e.value.get("id") for e in reversed(own))
    for plan_id in ids:
        found = load_plan(ctx.store, plan_id)
        if found and found[0].status == status:
            return plan_id
    raise ToolError("Nie ma planu " + ("do zatwierdzenia. Najpierw policz plan (propose_fuel_plan)." if status == "proposed"
                                       else "zatwierdzonego. Najpierw zatwierdź plan (approve_plan)."))


def _approve(ctx: ToolContext, args: PlanIdInput) -> Approval:
    plan_id = args.plan_id or _latest_plan(ctx, "proposed")
    found = load_plan(ctx.store, plan_id)
    if found is None:
        raise ToolError(f"Nie ma planu {plan_id}. Najpierw policz plan (propose_fuel_plan).")
    plan, event = found
    if plan.status != "proposed":
        raise ToolError(f"Plan {plan.id} ma już status {plan.status}; policz nowy plan (propose_fuel_plan).")
    if plan.power is None and not plan.queue:
        raise ToolError(f"Plan {plan.id} jest pusty, nie ma czego zatwierdzać: {'; '.join(plan.warnings) or 'brak danych'}.")

    def allow() -> ToolResult:
        auto_backup(ctx.store, "approve_plan")
        return _event_result(f"Plan {plan.id} zatwierdzony przez {ctx.operator}.", approve_plan(ctx.store, plan.id, ctx.operator))

    def reject() -> ToolResult:
        rejected = reject_plan(ctx.store, plan.id, ctx.operator)
        return _event_result(
            f"Plan {plan.id} odrzucony przez {ctx.operator}. Nic nie zostało zlecone. Możesz policzyć nowy plan "
            "(np. na inną liczbę godzin) albo najpierw odświeżyć dane (import_bundle, ingest_source).",
            rejected,
        )

    return Approval(
        title=f"Zatwierdzić plan {plan.id}?",
        text=describe_plan(plan),
        details={"plan_id": plan.id, "plan_event_id": event.id},
        on_allow=allow,
        on_reject=reject,
    )


def _delivery(ctx: ToolContext, args: DeliveryInput) -> Approval:
    plan_id = args.plan_id or _latest_plan(ctx, "approved")
    found = load_plan(ctx.store, plan_id)
    if found is None:
        raise ToolError(f"Nie ma planu {plan_id}. Tankowanie wymaga zatwierdzonego planu (approve_plan).")
    plan, _ = found
    if plan.status != "approved":
        raise ToolError(f"Plan {plan.id} ma status {plan.status}; tankowanie wymaga zatwierdzonego planu (approve_plan).")
    planned = sum(s.liters for s in plan.queue if s.generator_id == args.generator_id)
    if not planned:
        queue = ", ".join(s.generator_id for s in plan.queue) or "pusta"
        raise ToolError(f"Agregatu {args.generator_id} nie ma w kolejce planu {plan.id} (kolejka: {queue}).")
    done = sum(
        e.value["liters"]
        for e in ctx.store.all(type=EventType.delivery, node=ctx.node)
        if e.value.get("plan_id") == plan.id and e.value.get("generator_id") == args.generator_id
    )
    after = done + args.liters
    lines = [
        f"Tankowanie {args.generator_id}: {args.liters:g} l, plan {plan.id}.",
        f"Kierowca: {args.kierowca or 'nie podano'}. Zleca: {ctx.operator}.",
        f"W planie {planned:g} l, zatankowano już {done:g} l, po tym wpisie {after:g} l.",
    ]
    over = after - planned
    if over > 0:
        lines.append(f"UWAGA: to {over:g} l ponad plan dla {args.generator_id}.")

    def allow() -> ToolResult:
        event = record_delivery(ctx.store, plan.id, args.generator_id, args.liters, ctx.operator, args.kierowca)
        return _event_result(f"Zapisano tankowanie {args.generator_id}: {args.liters:g} l wg planu {plan.id}.", event)

    def reject() -> ToolResult:
        return ToolResult(
            summary=f"Brak zgody na zapis tankowania ({ctx.operator}). W ewidencji nic się nie zmieniło. "
            "Sprawdź z operatorem agregat i liczbę litrów.",
            data={"plan_id": plan.id, "generator_id": args.generator_id, "decision": "rejected"},
            event_ids=[],
        )

    return Approval(
        title=f"Zapisać tankowanie {args.generator_id}: {args.liters:g} l?",
        text="\n".join(lines),
        details={
            "plan_id": plan.id, "generator_id": args.generator_id, "liters": args.liters, "kierowca": args.kierowca,
            "planned": planned, "done": done, "over_plan": max(over, 0),
        },
        on_allow=allow,
        on_reject=reject,
        allow_label="Zapisz tankowanie",
        reject_label="Nie zapisuj",
    )


def _audit(ctx: ToolContext, args: AuditInput) -> ToolResult:
    if ctx.box is None:
        raise ToolError("Czarna skrzynka nie jest dostępna w tej sesji.")
    return audit_log(ctx.box, args.n)


_LINKS = {"_pochodzi_z": "Kopia z pakietu; oryginał", "potwierdza": "Potwierdza odczyt"}
_MAX_MATCHES = 5
_MAX_VALUE_CHARS = 400


def _numbers(obj: Any) -> list[float]:
    if isinstance(obj, bool):
        return []
    if isinstance(obj, (int, float)):
        return [float(obj)]
    if isinstance(obj, dict):
        return [n for v in obj.values() for n in _numbers(v)]
    if isinstance(obj, list):
        return [n for v in obj for n in _numbers(v)]
    return []


def _find_events(ctx: ToolContext, ref: str) -> list[Event]:
    raw = re.sub(r"^\[?(ev:)?|\]$", "", ref.strip()).strip().lower()
    events = ctx.store.all()
    if re.fullmatch(r"[0-9a-f]{4,64}", raw):
        by_id = [e for e in events if e.id.startswith(raw)]
        if by_id:
            return by_id
    try:
        number = float(raw.replace(" ", "").replace(",", "."))
    except ValueError:
        raise ToolError(f"{ref} nie jest ani id zdarzenia, ani liczbą. Podaj id z cytatu [ev:…].") from None
    return [e for e in reversed(events) if number in _numbers(e.value)]


def _kept_home(ctx: ToolContext, event: Event) -> set[str]:
    """Pola zdarzenia tego węzła, które nie wychodzą w pakiecie (np. ceny stacji)."""
    try:
        profile = node_profile(ctx)
    except ToolError:
        return set()
    return {k for k in event.value if k not in profile.export or k in profile.never} if event.node == ctx.node else set()


def _describe_event(ctx: ToolContext, event: Event) -> tuple[list[str], list[str]]:
    # Na stacji model wypisywał cenę i obroty przy pytaniu o pakiet, jakby szły do gminy.
    hidden = _kept_home(ctx, event) - set(_LINKS)
    shown = {k: v for k, v in event.value.items() if k not in _LINKS and k not in hidden}
    value = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}" for k, v in shown.items())
    if len(value) > _MAX_VALUE_CHARS:
        value = value[: _MAX_VALUE_CHARS - 1] + "…"
    lines = [
        f"ev:{event.id[:8]}: {event.subject} ({event.type}), węzeł {event.node}, wpisał {event.author}, "
        f"{event.ts:%Y-%m-%d %H:%M} UTC.",
        f"  Plik {event.source.file}, miejsce {event.source.locator}.",
        f"  Wartość: {value or 'brak'}.",
    ]
    if hidden:
        lines.append("  Pola, które nie wychodzą ze stacji (np. ceny, obroty), pominięto.")
    ids = [event.id]
    current, seen = event, {event.id}
    # Łańcuch: kopia w pakiecie → oryginał stacji, potwierdzenie → odczyt zdjęcia.
    while (link := next(((k, current.value[k]) for k in _LINKS if isinstance(current.value.get(k), str)), None)) is not None:
        label, target_id = _LINKS[link[0]], link[1]
        target = ctx.store.get(target_id)
        if target is None or target_id in seen:
            lines.append(f"  {label} ev:{target_id[:8]} jest w dzienniku węzła {current.node}, nie w tym węźle.")
            break
        lines.append(f"  {label} ev:{target.id[:8]}: {target.subject}, plik {target.source.file}, miejsce {target.source.locator}.")
        ids.append(target.id)
        seen.add(target.id)
        current = target
    return lines, ids


def _show_source(ctx: ToolContext, args: SourceRefInput) -> ToolResult:
    found = _find_events(ctx, args.ref)
    if not found:
        raise ToolError(f"Nie ma zdarzenia ani wartości {args.ref} w dzienniku węzła {ctx.node}.")
    lines, ids = [], []
    for event in found[:_MAX_MATCHES]:
        more_lines, more_ids = _describe_event(ctx, event)
        lines += more_lines
        ids += [i for i in more_ids if i not in ids]
    if len(found) > _MAX_MATCHES:
        lines.append(f"Pasuje jeszcze {len(found) - _MAX_MATCHES} zdarzeń; podaj id z cytatu, żeby zawęzić.")
    return ToolResult(summary="\n".join(lines), data={"matches": len(found)}, event_ids=ids)


_INGEST = Tool("ingest_source", "Wczytuje Excel węzła (stany stacji albo agregaty gminy) do dziennika zdarzeń.", SourceInput, _ingest, "read")
_AUDIT = Tool(
    "audit_log",
    "Czarna skrzynka: co się działo w tym węźle (pytania operatora, wywołania narzędzi, zgody i odmowy, odpowiedzi agenta).",
    AuditInput, _audit, "read",
)
_SHOW_SOURCE = Tool(
    "show_source",
    "Skąd jest liczba albo fakt: plik, komórka, wartość, autor i pochodzenie zdarzenia (np. aż do Excela stacji).",
    SourceRefInput, _show_source, "read",
)

STATION_TOOLS = [
    _INGEST,
    Tool("preview_export", "Pokazuje, co dokładnie wyjdzie ze stacji w pakiecie do gminy (tylko pola z białej listy).", NoInput, preview_tool, "read"),
    Tool("export_bundle", "Zapisuje pakiet .golab dla gminy do var/outbox. Wymaga zgody właściciela.", NoInput, export_tool, "edit"),
    _AUDIT,
    _SHOW_SOURCE,
]

GMINA_TOOLS = [
    _INGEST,
    Tool("import_bundle", "Importuje pakiet .golab ze stacji do dziennika gminy.", BundleInput, import_tool, "edit"),
    Tool("find_blocked_resources", "Stacje, które mają paliwo, ale dystrybutor nie działa (zablokowany zasób).", NoInput,
         lambda ctx, _: blocked_resources_report(ctx.store), "search"),
    Tool("forecast_generators", "Agregaty krytyczne według czasu do wyczerpania paliwa (najpilniejsze pierwsze).", NoInput,
         lambda ctx, _: forecast_generators(ctx.store), "search"),
    Tool("propose_fuel_plan", "Liczy plan: agregat mobilny na stację i kolejkę tankowania agregatów krytycznych.", PlanInput,
         lambda ctx, a: fuel_plan_report(ctx.store, a.hours), "think"),
    Tool("approve_plan", "Zatwierdza plan paliwowy. Wymaga zgody operatora gminy.", PlanIdInput, _approve, "edit"),
    Tool("record_delivery", "Zapisuje tankowanie agregatu według zatwierdzonego planu. Wymaga zgody operatora gminy.",
         DeliveryInput, _delivery, "edit"),
    Tool("fuel_ledger", "Ewidencja tankowań: kto ile zatankował, na czyje polecenie, porównanie z planem.", NoInput,
         lambda ctx, _: fuel_ledger(ctx.store), "read"),
    _AUDIT,
    _SHOW_SOURCE,
]


def tools_for(node: str) -> dict[str, Tool]:
    tools = GMINA_TOOLS if node == GMINA else STATION_TOOLS
    return {t.name: t for t in tools}


def operator_name() -> str:
    return os.environ.get("GOLAB_OPERATOR", "operator")
