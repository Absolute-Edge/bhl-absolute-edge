"""Rejestr narzędzi agenta: nazwa, opis, model wejścia (Pydantic → JSON Schema) i funkcja zwracająca ToolResult."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from golab.events.ledger import fuel_ledger, record_delivery
from golab.events.store import EventStore
from golab.profiles import load_profile
from golab.schemas import Event, FacilityProfile, ToolResult
from golab.sync.bundle import import_bundle, preview_export, write_bundle

log = logging.getLogger("golab.acp.tools")

STUBBED: list[str] = []

try:
    from golab.ingest.excel import ingest_source
except ImportError:
    from golab.acp.stubs import ingest_source

    STUBBED.append("ingest_source")
try:
    from golab.planning.fuel import blocked_resources_report, forecast_generators
except ImportError:
    from golab.acp.stubs import blocked_resources_report, forecast_generators

    STUBBED += ["find_blocked_resources", "forecast_generators"]
try:
    from golab.planning.plan import (
        approve_plan,
        describe_plan,
        fuel_plan_report,
        load_plan,
        reject_plan,
    )
except ImportError:
    from golab.acp.stubs import (
        approve_plan,
        describe_plan,
        fuel_plan_report,
        load_plan,
        reject_plan,
    )

    STUBBED += ["propose_fuel_plan", "approve_plan"]

GMINA = "gmina"
DEFAULT_SOURCES = {GMINA: "data/gmina/agregaty.xlsx"}
DEFAULT_STATION_SOURCE = "data/{slug}/stany.xlsx"
BUNDLE_DIRS = ("var/inbox", "var/outbox")


class ToolError(Exception):
    """Błąd, który model może naprawić (zła ścieżka, nieznany plan): trafia do niego jako wynik narzędzia."""


@dataclass
class ToolContext:
    store: EventStore
    node: str
    root: Path
    operator: str


@dataclass(frozen=True)
class Approval:
    """Wynik narzędzia, które wymaga zgody: co pokazać w oknie session/request_permission i co zrobić po decyzji."""

    title: str
    text: str
    details: dict[str, Any]
    on_allow: Callable[[], ToolResult]
    on_reject: Callable[[], ToolResult]
    allow_label: str = "Zatwierdź"
    reject_label: str = "Odrzuć"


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


class ExportInput(_In):
    to_node: str = Field(GMINA, description="Węzeł odbiorcy pakietu")


class PlanInput(_In):
    hours: float = Field(
        2.0, gt=0, le=24, description="Na ile godzin zasilić dystrybutor stacji. Pomiń, chyba że operator podał liczbę godzin."
    )


class PlanIdInput(_In):
    plan_id: str = Field(description="Id planu z wyniku propose_fuel_plan, np. plan-1a2b3c4d")


class DeliveryInput(_In):
    plan_id: str = Field(description="Id zatwierdzonego planu")
    generator_id: str = Field(description="Id agregatu z kolejki planu, np. AGR-P3")
    liters: float = Field(gt=0, description="Zatankowane litry")
    kierowca: str | None = Field(None, description="Kto fizycznie tankował (opcjonalnie)")


def _inside_root(ctx: ToolContext, raw: str) -> Path:
    path = (ctx.root / raw).resolve()
    if not path.is_relative_to(ctx.root.resolve()):
        raise ToolError(f"Ścieżka {raw} wychodzi poza katalog projektu")
    if not path.is_file():
        raise ToolError(f"Nie ma pliku {raw}")
    return path


def _default_source(node: str) -> str:
    return DEFAULT_SOURCES.get(node) or DEFAULT_STATION_SOURCE.format(slug=node.replace("-", "_"))


def _profile(ctx: ToolContext) -> FacilityProfile:
    for path in sorted((ctx.root / "config/profiles").glob("*.yaml")):
        profile = load_profile(path)
        if profile.node == ctx.node:
            return profile
    raise ToolError(f"Brak profilu eksportu dla węzła {ctx.node} w config/profiles/")


def _event_result(summary: str, event: Event) -> ToolResult:
    return ToolResult(summary=summary, data={"event_id": event.id, "value": event.value}, event_ids=[event.id])


def _ingest(ctx: ToolContext, args: SourceInput) -> ToolResult:
    return ingest_source(ctx.store, _inside_root(ctx, args.path or _default_source(ctx.node)))


def _bundle_summary(bundle, store: EventStore) -> ToolResult:
    origins = [e.value.get("_pochodzi_z", e.id) for e in bundle.events]
    keys = sorted({k for e in bundle.events for k in e.value if k != "_pochodzi_z"})
    lines = [f"Pakiet {bundle.from_node} → {bundle.to_node}: {len(bundle.events)} zdarzeń, pola: {', '.join(keys) or 'brak'}."]
    lines += [
        f"- {e.subject}: " + ", ".join(f"{k}={v}" for k, v in e.value.items() if k != "_pochodzi_z") + f" [ev:{o[:8]}]"
        for e, o in zip(bundle.events, origins)
    ]
    # Cytujemy oryginały z naszej bazy: zdarzenia po filtrze mają nowe id, których baza nie zna.
    return ToolResult(
        summary="\n".join(lines),
        data={"bundle_id": bundle.id, "to_node": bundle.to_node, "fields": keys, "events": len(bundle.events)},
        event_ids=[o for o in origins if store.get(o)],
    )


def _preview(ctx: ToolContext, args: ExportInput) -> ToolResult:
    return _bundle_summary(preview_export(ctx.store, _profile(ctx), args.to_node), ctx.store)


def _export(ctx: ToolContext, args: ExportInput) -> Approval:
    # Zapisujemy dokładnie ten pakiet, który właściciel zobaczył w oknie zgody, a nie liczony od nowa.
    bundle = preview_export(ctx.store, _profile(ctx), args.to_node)
    if not bundle.events:
        raise ToolError("Nie ma czego wysłać: najpierw wczytaj Excel stacji (ingest_source).")
    preview = _bundle_summary(bundle, ctx.store)
    sent = set(preview.data["fields"]) | {"_pochodzi_z"}
    kept = sorted({k for e in ctx.store.all(node=ctx.node) for k in e.value} - sent)
    text = "\n".join([
        preview.summary,
        f"Zostają na stacji (nie wychodzą): {', '.join(kept) or 'nic więcej'}.",
        f"Pakiet trafi do var/outbox; zanosi go patrol do węzła {bundle.to_node}.",
    ])

    def allow() -> ToolResult:
        path = write_bundle(bundle, ctx.root / "var/outbox")
        return preview.model_copy(update={"summary": f"Zapisano {path.relative_to(ctx.root)}.\n{preview.summary}"})

    def reject() -> ToolResult:
        return ToolResult(
            summary=f"Brak zgody na eksport ({ctx.operator}). Pakiet nie został zapisany i nic nie opuściło stacji. "
            "Możesz pokazać podgląd (preview_export) albo poprosić o eksport ponownie.",
            data={"bundle_id": bundle.id, "decision": "rejected"},
            event_ids=[],
        )

    return Approval(
        title=f"Wysłać pakiet do {bundle.to_node}?",
        text=text,
        details={"bundle_id": bundle.id, "to_node": bundle.to_node, "fields": preview.data["fields"], "kept": kept},
        on_allow=allow,
        on_reject=reject,
        allow_label="Wyślij pakiet",
        reject_label="Nie wysyłaj",
    )


def _newest_bundle(ctx: ToolContext) -> str:
    found = [p for d in BUNDLE_DIRS for p in (ctx.root / d).glob(f"*__{ctx.node}__*.golab")]
    if not found:
        raise ToolError(f"Brak pakietów dla węzła {ctx.node} w {' ani '.join(BUNDLE_DIRS)}")
    return str(max(found, key=lambda p: p.stat().st_mtime).relative_to(ctx.root))


def _import(ctx: ToolContext, args: BundleInput) -> ToolResult:
    raw = args.path or _newest_bundle(ctx)
    report = import_bundle(ctx.store, _inside_root(ctx, raw))
    return ToolResult(
        summary=f"Zaimportowano {raw}: nowe zdarzenia {report.added}, duplikaty {report.duplicates}.",
        data=report.model_dump(),
        event_ids=report.event_ids,
    )


def _approve(ctx: ToolContext, args: PlanIdInput) -> Approval:
    found = load_plan(ctx.store, args.plan_id)
    if found is None:
        raise ToolError(f"Nie ma planu {args.plan_id}. Najpierw policz plan (propose_fuel_plan).")
    plan, event = found
    if plan.status != "proposed":
        raise ToolError(f"Plan {plan.id} ma już status {plan.status}; policz nowy plan (propose_fuel_plan).")

    def allow() -> ToolResult:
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


def _delivery(ctx: ToolContext, args: DeliveryInput) -> ToolResult:
    event = record_delivery(ctx.store, args.plan_id, args.generator_id, args.liters, ctx.operator, args.kierowca)
    return _event_result(f"Zapisano tankowanie {args.generator_id}: {args.liters:g} l wg planu {args.plan_id}.", event)


_INGEST = Tool("ingest_source", "Wczytuje Excel węzła (stany stacji albo agregaty gminy) do dziennika zdarzeń.", SourceInput, _ingest, "read")

STATION_TOOLS = [
    _INGEST,
    Tool("preview_export", "Pokazuje, co dokładnie wyjdzie ze stacji w pakiecie do gminy (tylko pola z białej listy).", ExportInput, _preview, "read"),
    Tool("export_bundle", "Zapisuje pakiet .golab dla gminy do var/outbox. Wymaga zgody właściciela.", ExportInput, _export, "edit"),
]

GMINA_TOOLS = [
    _INGEST,
    Tool("import_bundle", "Importuje pakiet .golab ze stacji do dziennika gminy.", BundleInput, _import, "read"),
    Tool("find_blocked_resources", "Stacje, które mają paliwo, ale dystrybutor nie działa (zablokowany zasób).", NoInput,
         lambda ctx, _: blocked_resources_report(ctx.store), "search"),
    Tool("forecast_generators", "Agregaty krytyczne według czasu do wyczerpania paliwa (najpilniejsze pierwsze).", NoInput,
         lambda ctx, _: forecast_generators(ctx.store), "search"),
    Tool("propose_fuel_plan", "Liczy plan: agregat mobilny na stację i kolejkę tankowania agregatów krytycznych.", PlanInput,
         lambda ctx, a: fuel_plan_report(ctx.store, a.hours), "think"),
    Tool("approve_plan", "Zatwierdza plan paliwowy. Wymaga zgody operatora gminy.", PlanIdInput, _approve, "edit"),
    Tool("record_delivery", "Zapisuje tankowanie agregatu według zatwierdzonego planu.", DeliveryInput, _delivery, "edit"),
    Tool("fuel_ledger", "Ewidencja tankowań: kto ile zatankował, na czyje polecenie, porównanie z planem.", NoInput,
         lambda ctx, _: fuel_ledger(ctx.store), "read"),
]


def tools_for(node: str) -> dict[str, Tool]:
    tools = GMINA_TOOLS if node == GMINA else STATION_TOOLS
    return {t.name: t for t in tools}


def operator_name() -> str:
    return os.environ.get("GOLAB_OPERATOR", "operator")
