"""Rejestr narzędzi agenta: nazwa, opis, model wejścia (Pydantic → JSON Schema) i funkcja zwracająca ToolResult."""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from golab.audit.blackbox import BlackBox, audit_log
from golab.events.backup import auto_backup
from golab.events.ledger import fuel_ledger, record_delivery
from golab.events.store import EventStore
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
from golab.profiles import load_profile
from golab.schemas import Event, EventType, FacilityProfile, ToolResult
from golab.sync.bundle import ALLOW_UNSIGNED_ENV, BundleError, import_bundle, preview_export, unsigned_allowed, write_bundle
from golab.sync.crypto import KEYS_DIR, NodeKeys, PublicKeys, load_keys, load_trusted

log = logging.getLogger("golab.acp.tools")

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
    box: BlackBox | None = None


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


def _inside_root(ctx: ToolContext, raw: str) -> Path:
    path = (ctx.root / raw).resolve()
    if not path.is_relative_to(ctx.root.resolve()):
        raise ToolError(f"Ścieżka {raw} wychodzi poza katalog projektu")
    if not path.is_file():
        raise ToolError(f"Nie ma pliku {raw}")
    return path


def own_source(node: str) -> str:
    """Excel tego węzła, względem katalogu projektu."""
    return DEFAULT_SOURCES.get(node) or DEFAULT_STATION_SOURCE.format(slug=node.replace("-", "_"))


def _profile(ctx: ToolContext) -> FacilityProfile:
    for path in sorted((ctx.root / "config/profiles").glob("*.yaml")):
        profile = load_profile(path)
        if profile.node == ctx.node:
            return profile
    raise ToolError(f"Brak profilu eksportu dla węzła {ctx.node} w config/profiles/")


def _node_keys(ctx: ToolContext) -> NodeKeys | None:
    # Ta sama reguła co golab export/import (sync/cli.py): bez kluczy węzeł działa tylko w jawnym trybie testowym.
    keys_dir = ctx.root / KEYS_DIR
    if (keys_dir / f"{ctx.node}.key").exists():
        return load_keys(ctx.node, keys_dir)
    if (keys_dir / "trusted.json").exists():
        raise ToolError(
            f"Jest {KEYS_DIR}/trusted.json, ale brak klucza węzła {KEYS_DIR}/{ctx.node}.key, więc pakiet nie zostanie "
            f"ani wysłany, ani przyjęty. Operator musi przywrócić klucz z kopii albo wygenerować nowy: "
            f"golab keys --node {ctx.node} (i golab trust u pozostałych węzłów)."
        )
    if not unsigned_allowed():
        raise ToolError(
            f"Węzeł {ctx.node} nie ma kluczy w {KEYS_DIR}/, a pakiety bez podpisu są wyłączone. Operator musi "
            f"wygenerować klucze: golab keys --node {ctx.node}, potem golab trust --node <inny węzeł> --pub <jego plik .pub>. "
            f"Tylko testy i szybkie demo: {ALLOW_UNSIGNED_ENV}=1."
        )
    return None


def _trusted(ctx: ToolContext) -> dict[str, PublicKeys]:
    return load_trusted(ctx.root / KEYS_DIR / "trusted.json")


def _event_result(summary: str, event: Event) -> ToolResult:
    return ToolResult(summary=summary, data={"event_id": event.id, "value": event.value}, event_ids=[event.id])


def _ingest(ctx: ToolContext, args: SourceInput) -> ToolResult:
    return ingest_source(ctx.store, _inside_root(ctx, args.path or own_source(ctx.node)), root=ctx.root)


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


# Odbiorcy nie wybiera model: w MVP stacja wysyła tylko do gminy, a zmyślona nazwa węzła
# (np. „gmina-orlik”) dawała pakiet, którego gmina nigdy nie znajdzie.
def _preview(ctx: ToolContext, args: NoInput) -> ToolResult:
    return _bundle_summary(preview_export(ctx.store, _profile(ctx), GMINA), ctx.store)


def _export(ctx: ToolContext, args: NoInput) -> Approval:
    # Zapisujemy dokładnie ten pakiet, który właściciel zobaczył w oknie zgody, a nie liczony od nowa.
    bundle = preview_export(ctx.store, _profile(ctx), GMINA)
    if not bundle.events:
        raise ToolError("Nie ma czego wysłać: najpierw wczytaj Excel stacji (ingest_source).")
    keys = _node_keys(ctx)
    recipient = None
    if keys is not None:
        recipient = _trusted(ctx).get(bundle.to_node)
        if recipient is None:
            raise ToolError(
                f"Brak klucza węzła {bundle.to_node} w {KEYS_DIR}/trusted.json, więc pakietu nie da się zaszyfrować. "
                f"Operator musi dodać klucz: golab trust --node {bundle.to_node} --pub <plik .pub>."
            )
    preview = _bundle_summary(bundle, ctx.store)
    sent = set(preview.data["fields"]) | {"_pochodzi_z"}
    kept = sorted({k for e in ctx.store.all(node=ctx.node) for k in e.value} - sent)
    text = "\n".join([
        preview.summary,
        f"Zostają na stacji (nie wychodzą): {', '.join(kept) or 'nic więcej'}.",
        f"Podpisany kluczem {ctx.node} i zaszyfrowany dla {bundle.to_node}." if keys
        else f"NIEPODPISANY: bez podpisu i szyfrowania (tryb testowy {ALLOW_UNSIGNED_ENV}=1).",
        f"Pakiet trafi do var/outbox; zanosi go patrol do węzła {bundle.to_node}.",
    ])

    def allow() -> ToolResult:
        path = write_bundle(bundle, ctx.root / "var/outbox", keys=keys, recipient=recipient)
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
        details={
            "bundle_id": bundle.id, "to_node": bundle.to_node, "fields": preview.data["fields"], "kept": kept,
            "signed": keys is not None, "encrypted": keys is not None,
        },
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
    keys = _node_keys(ctx)
    try:
        report = import_bundle(ctx.store, _inside_root(ctx, raw), keys=keys, trusted=_trusted(ctx))
    except BundleError as exc:
        raise ToolError(f"{exc}. Pakiet odrzucony, nic nie zostało zaimportowane.") from exc
    # Węzeł z kluczami przyjmuje tylko podpisane pakiety, a bez kluczy tylko niepodpisane.
    signed = keys is not None
    return ToolResult(
        summary=f"Zaimportowano {raw} ({'podpis sprawdzony' if signed else 'bez podpisu'}): "
        f"nowe zdarzenia {report.added}, duplikaty {report.duplicates}.",
        data={**report.model_dump(), "signed": signed},
        event_ids=report.event_ids,
    )


# Model przepisywał id z przykładu w opisie albo zmyślał je, gdy nie było go w historii rozmowy,
# więc domyślnie bierzemy plan wskazany przez dziennik; operator i tak widzi go w oknie zgody.
def _latest_plan(ctx: ToolContext, status: str) -> str:
    ids = dict.fromkeys(e.value.get("id") for e in reversed(ctx.store.all(type=EventType.plan, subject=PLAN_SUBJECT)))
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


def _delivery(ctx: ToolContext, args: DeliveryInput) -> ToolResult:
    plan_id = args.plan_id or _latest_plan(ctx, "approved")
    event = record_delivery(ctx.store, plan_id, args.generator_id, args.liters, ctx.operator, args.kierowca)
    return _event_result(f"Zapisano tankowanie {args.generator_id}: {args.liters:g} l wg planu {plan_id}.", event)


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
        profile = _profile(ctx)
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
    Tool("preview_export", "Pokazuje, co dokładnie wyjdzie ze stacji w pakiecie do gminy (tylko pola z białej listy).", NoInput, _preview, "read"),
    Tool("export_bundle", "Zapisuje pakiet .golab dla gminy do var/outbox. Wymaga zgody właściciela.", NoInput, _export, "edit"),
    _AUDIT,
    _SHOW_SOURCE,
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
    _AUDIT,
    _SHOW_SOURCE,
]


def tools_for(node: str) -> dict[str, Tool]:
    tools = GMINA_TOOLS if node == GMINA else STATION_TOOLS
    return {t.name: t for t in tools}


def operator_name() -> str:
    return os.environ.get("GOLAB_OPERATOR", "operator")
