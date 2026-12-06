"""Rejestr narzędzi agenta: nazwa, opis, model wejścia (Pydantic → JSON Schema) i funkcja zwracająca ToolResult."""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from golab.acp.base import GMINA, Approval, ToolContext, ToolError, inside_root
from golab.acp.bundles import export_tool, import_tool, node_profile, preview_tool
from golab.acp.explain import ExplainInput, explain_event
from golab.acp.facility import facility_status, municipality_status
from golab.acp.patrol import propose_patrol_route
from golab.acp.provenance import Provenance, with_origin
from golab.audit.blackbox import audit_log
from golab.events.backup import auto_backup
from golab.events.ledger import fuel_ledger, record_delivery
from golab.events.wydania import PLAN_SUBJECT as OPERATIONAL_SUBJECT
from golab.ingest.card import STATION_TYPE, profile_for
from golab.ingest.excel import PHOTO_SUFFIXES, ingest_source
from golab.ingest.mcp_client import call_once, discover, input_model
from golab.ingest.photo import confirm_reading, ingest_photo
from golab.llm.vision import read_image
from golab.logistics.plan import (
    _hm, approve_operational_plan, describe_operational_plan, load_operational_plan, propose_operational_plan, reject_operational_plan,
)
from golab.planning.advice import advise
from golab.planning.fuel import blocked_resources_report, cite, fmt, forecast_generators
from golab.planning.impact import impact_analysis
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
from golab.planning.situation import SYMBOL, situation_overview
from golab.schemas import Event, EventType, Source, ToolResult

log = logging.getLogger("golab.acp.tools")

DEFAULT_SOURCES = {GMINA: "data/gmina/agregaty.xlsx"}
# Najpierw Excel stacji z MVP, potem karta placówki z gminy v2.
NODE_SOURCES = ("data/{slug}/stany.xlsx", "data/gmina_v2/placowki/{node}.xlsx")
LOW_CONFIDENCE = 0.8
# Osobny temat, żeby odrzucenie zdjęcia nigdy nie wyglądało na odczyt ani nie dało się go pomylić z potwierdzeniem.
REJECTED_READING = "odczyt_zeszytu_odrzucony"
# Narzędzia gminy v2 (#104) włączone tylko z GOLAB_V2_TOOLS=1, po zielonym benchu na qwen3.5:4b.
V2_TOOLS_ENV = "GOLAB_V2_TOOLS"
# Komenda serwera MCP systemu klienta (#249), np. "python -m golab.ingest.system_apteki_mcp".
MCP_ENV = "GOLAB_MCP"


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
    ref: str = Field(description="Id zdarzenia z cytatu [ev:XXXXXXXX] w odpowiedzi albo liczba z odpowiedzi (np. 8000)")


class NodeInput(_In):
    node: str | None = Field(None, description="Placówka, np. stacja-orlik albo „Orlik”; puste = wszystkie placówki z pakietów")


class PlanInput(_In):
    hours: float = Field(
        2.0, gt=0, le=24, description="Na ile godzin zasilić dystrybutor stacji. Pomiń, chyba że operator podał liczbę godzin."
    )


class PlanIdInput(_In):
    plan_id: str | None = Field(None, description="Id planu z wyniku propose_fuel_plan; puste = ostatni zaproponowany plan")


class ImpactInput(_In):
    co_jesli: list[str] = Field(default_factory=list, description='Węzły grafu, które tracą prąd albo funkcję teraz, np. ["SUW-1"]; puste = kiedy każda placówka traci funkcję')


class AnyPlanIdInput(_In):
    plan_id: str | None = Field(None, description="Id planu z wyniku propose_operational_plan albo propose_fuel_plan; puste = ostatni zaproponowany plan")


class DeliveryInput(_In):
    plan_id: str | None = Field(None, description="Id zatwierdzonego planu; puste = ostatni zatwierdzony plan")
    generator_id: str = Field(description="Id agregatu z kolejki planu, np. AGR-P3")
    liters: float = Field(gt=0, description="Zatankowane litry")
    kierowca: str | None = Field(None, description="Kto fizycznie tankował (opcjonalnie)")


class PhotoInput(_In):
    path: str = Field(
        description="Ścieżka do zdjęcia zeszytu agregatu (.png/.jpg) względem katalogu projektu, np. data/dps/zeszyt_agregatu/kartka1.png"
    )


def own_source(node: str, root: Path | None = None) -> str:
    """Excel tego węzła względem katalogu projektu: pierwszy istniejący w `root`, inaczej pierwszy kandydat."""
    if node in DEFAULT_SOURCES:
        return DEFAULT_SOURCES[node]
    candidates = [c.format(slug=node.replace("-", "_"), node=node) for c in NODE_SOURCES]
    return next((c for c in candidates if root is not None and (root / c).is_file()), candidates[0])


def node_source(ctx: ToolContext) -> str:
    return ctx.source or own_source(ctx.node, ctx.root)


def _event_result(summary: str, event: Event) -> ToolResult:
    return ToolResult(summary=summary, data={"event_id": event.id, "value": event.value}, event_ids=[event.id])


def _ingest(ctx: ToolContext, args: SourceInput) -> ToolResult:
    return ingest_source(ctx.store, inside_root(ctx, args.path or node_source(ctx)), root=ctx.root)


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
    operational = load_operational_plan(ctx.store, plan_id)
    if operational is not None:
        return _approve_operational(ctx, operational)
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


def _approve_operational(ctx: ToolContext, plan: dict) -> Approval:
    if plan["status"] != "proposed":
        raise ToolError(f"Plan {plan['id']} ma już status {plan['status']}; policz nowy plan (propose_operational_plan).")
    if not plan["przydzialy"] and not plan["trasy"]:
        raise ToolError(f"Plan {plan['id']} jest pusty, nie ma czego zatwierdzać: {'; '.join(plan['ostrzezenia']) or 'brak danych'}.")

    def allow() -> ToolResult:
        auto_backup(ctx.store, "approve_plan")
        ev = approve_operational_plan(ctx.store, plan["id"], ctx.operator)
        return ToolResult(summary=f"Plan operacyjny {plan['id']} zatwierdzony przez {ctx.operator}.",
                          data={"plan_id": plan["id"], "status": ev.value["status"], "event_id": ev.id}, event_ids=[ev.id])

    def reject() -> ToolResult:
        ev = reject_operational_plan(ctx.store, plan["id"], ctx.operator)
        return ToolResult(
            summary=f"Plan operacyjny {plan['id']} odrzucony przez {ctx.operator}. Nic nie zostało zlecone. Możesz policzyć nowy plan "
            "(propose_operational_plan) albo najpierw odświeżyć dane (import_bundle, ingest_source).",
            data={"plan_id": plan["id"], "status": ev.value["status"], "event_id": ev.id}, event_ids=[ev.id])

    return Approval(
        title=f"Zatwierdzić plan operacyjny {plan['id']}?",
        text=describe_operational_plan(plan),
        details={"plan_id": plan["id"]},
        on_allow=allow,
        on_reject=reject,
    )


def _latest_proposed(ctx: ToolContext) -> str:
    for event in reversed(ctx.store.all(type=EventType.plan, node=ctx.node)):
        plan_id = event.value.get("id")
        if event.subject == OPERATIONAL_SUBJECT:
            found = load_operational_plan(ctx.store, plan_id)
            status = found and found["status"]
        elif event.subject == PLAN_SUBJECT:
            found = load_plan(ctx.store, plan_id)
            status = found and found[0].status
        else:
            continue
        if status == "proposed":
            return plan_id
    raise ToolError("Nie ma planu do zatwierdzenia. Najpierw policz plan (propose_operational_plan albo propose_fuel_plan).")


def _approve_any(ctx: ToolContext, args: AnyPlanIdInput) -> Approval:
    return _approve(ctx, PlanIdInput(plan_id=args.plan_id or _latest_proposed(ctx)))


# Pełny wynik v2 nie mieścił się w num_ctx 4096 qwen3.5:4b (bench #104): model dostaje najwyżej tyle linii, po jednym cytacie.
V2_TOP = 6


def _cite1(zrodla) -> str:
    return f" [{zrodla[0]}]" if zrodla else ""


def _span(a, b) -> str:
    a, b = _hm(a), _hm(b)
    return a if a == b else f"{a}–{b}"


def _more(items: list, what: str) -> list[str]:
    return [f"…i jeszcze {len(items) - V2_TOP} {what}."] if len(items) > V2_TOP else []


def _compact(full: ToolResult, lines: list[str], data: dict) -> ToolResult:
    summary = "\n".join(lines)
    return ToolResult(summary=summary, data=data, event_ids=[i for i in full.event_ids if f"ev:{i[:8]}" in summary])


def _situation(ctx: ToolContext, _) -> ToolResult:
    full = situation_overview(ctx.store)
    items = full.data["kolejka"]
    if not items:
        return full
    lines = ["Kolejka (najpilniejsze najpierw):"]
    for n, it in enumerate(items[:V2_TOP], 1):
        line = f"{n}. {SYMBOL[it['poziom']]} {it['czynnosc']} — termin {_span(it['termin_min'], it['termin_max'])}"
        line += f", {fmt(it['ludzie'])} osób" if it.get("ludzie") else ""
        line += f"; odblokowuje: {', '.join(it['odblokowuje'])}" if it.get("odblokowuje") else ""
        lines.append(line + _cite1(it["zrodla"]))
    lines += _more(items, "pozycji niżej w kolejce")
    return _compact(full, lines, {"pozycji": len(items)})


def _impact(ctx: ToolContext, a: ImpactInput) -> ToolResult:
    full = impact_analysis(ctx.store, co_jesli=a.co_jesli)
    d = full.data
    # placówki i odbiorcy z rejestru; zasoby (AGR-*, Z1) widać w łańcuchu „przez”
    rows = [p for p in d["placowki"] if p["termin_min"] and p["nazwa"]]
    if not rows and not d["co_jesli"]:
        return full
    lines = ["Najwcześniejsza utrata funkcji:"]
    for p in rows[:V2_TOP]:
        line = f"- {p['nazwa']} ({p['id']}) o {_span(p['termin_min'], p['termin_max'])}"
        line += f" przez {' → '.join(p['przyczyna'])}" if len(p["przyczyna"]) > 1 else ""
        line += f", {fmt(p['ludzie'])} osób" if p["ludzie"] else ""
        lines.append(line + _cite1(p["zrodla"]))
    lines += _more(rows, "placówek później")
    if d["co_jesli"]:
        line = (f"Jeśli {', '.join(d['co_jesli'])} padnie teraz: dotknięte {d['liczba_dotknietych']}, "
                f"ludzi {fmt(d['ludzie_dotknieci'])}")
        line += (": " + "; ".join(f"{r['id']} o {_hm(r['termin_po'])}" for r in d["dotkniete"][:V2_TOP])
                 if d["dotkniete"] else ", nie widzę dodatkowo dotkniętych węzłów")
        lines.append(line + ".")
    if d["ostrzezenia"]:
        lines.append("Ostrzeżenia: " + "; ".join(d["ostrzezenia"][:3]) + ".")
    return _compact(full, lines, {"co_jesli": d["co_jesli"], "liczba_dotknietych": d["liczba_dotknietych"],
                                  "ludzie_dotknieci": d["ludzie_dotknieci"]})


def _propose(ctx: ToolContext, _) -> ToolResult:
    full = propose_operational_plan(ctx.store)
    plan = full.data["plan"]
    przydzialy, trasy = plan["przydzialy"], plan["trasy"]
    lines = [f"Plan operacyjny {plan['id']} ({plan['status']})" + (", warunkowy" if plan.get("warunkowy") else "")
             + f": przydziałów {len(przydzialy)}, tras {len(trasy)}."]
    for n, p in enumerate(przydzialy[:V2_TOP], 1):
        line = f"{n}. {p['zasob']}" + (f" {fmt(p['moc_kw'])} kW" if p.get("moc_kw") is not None else "")
        line += f" {p['od']} → {p['do']}: {fmt(p['ilosc'])}" + (f" {p['jm']}" if p.get("jm") else "")
        line += f", przyjazd {_hm(p.get('przyjazd'))}" + (f", pojazd {p['pojazd']}" if p.get("pojazd") else "")
        lines.append(line + _cite1(p.get("zrodla")))
    lines += _more(przydzialy, "przydziałów")
    for u in plan["niezaspokojone"][:V2_TOP]:
        lines.append(f"Niezaspokojone: {u['potrzeba']}: {u['powod']}" + _cite1(u.get("zrodla")))
    if trasy:
        lines.append("Trasy: " + ", ".join(f"{t['pojazd']} wyjazd {_hm(t.get('wyjazd'))}" for t in trasy) + ".")
    if plan["ostrzezenia"]:
        lines.append("Ostrzeżenia: " + "; ".join(plan["ostrzezenia"][:3]) + ".")
    lines.append("Pełny plan z trasami i odrzuconymi kandydatami operator zobaczy w oknie zatwierdzenia (approve_plan).")
    return _compact(full, lines, {"plan_id": plan["id"], "status": plan["status"], "plan_event_id": full.data["plan_event_id"]})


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


def _flag(v: dict[str, Any]) -> str:
    if v["paliwo_litry"] is None:
        return " – SPRAWDŹ: nieczytelny stan paliwa, nie zostanie potwierdzony"
    if v["pewnosc"] is None or v["pewnosc"] < LOW_CONFIDENCE:
        return " – SPRAWDŹ: niska pewność odczytu"
    if v["wpisal"] is None:
        return " – SPRAWDŹ: nieczytelne, kto wpisał"
    return ""


def _read_photo(ctx: ToolContext, args: PhotoInput) -> ToolResult | Approval:
    path = inside_root(ctx, args.path)
    if path.suffix.lower() not in PHOTO_SUFFIXES:
        raise ToolError(f"{args.path} nie jest zdjęciem (.jpg, .jpeg, .png)")
    # Odczyty zapisane jako niepotwierdzone: do rachunków wejdą dopiero po zgodzie operatora.
    result = ingest_photo(ctx.store, path, read_image, ctx.root)
    if not result.event_ids:
        return result
    events = [ctx.store.get(i) for i in result.event_ids]
    file, agregat = result.data["file"], result.data["agregat_id"]
    name = Path(file).name

    lines, to_check = [f"Odczyt zdjęcia {file}, agregat {agregat}:"], []
    for ev in events:
        v = ev.value
        paliwo = f"{fmt(v['paliwo_litry'])} l" if v["paliwo_litry"] is not None else "paliwo nieczytelne"
        pewnosc = v["pewnosc"] if v["pewnosc"] is not None else "brak"
        flag = _flag(v)
        if flag:
            to_check.append(ev.source.locator)
        lines.append(
            f"{name} {ev.source.locator}: {v['data']} {v['godzina']}, {paliwo}, "
            f"wpisał {v['wpisal'] or 'nieczytelne'}, pewność {pewnosc}{flag}"
        )
    if result.data["warnings"]:
        lines.append("Ostrzeżenia: " + "; ".join(result.data["warnings"]))
    lines.append("Po zatwierdzeniu odczyty wejdą do prognozy paliwa i planu.")

    def allow() -> ToolResult:
        ids, parts = [], []
        for ev in events:
            where, litry = f"{name} {ev.source.locator}", ev.value["paliwo_litry"]
            if litry is None:
                parts.append(f"{where}: paliwo nieczytelne, nie potwierdzono – wpisz stan ręcznie")
                continue
            try:
                confirmed = confirm_reading(ctx.store, ev.id, ctx.operator)
            except ValueError as exc:  # to samo zdjęcie drugi raz daje te same zdarzenia
                parts.append(f"{where}: {exc}")
            else:
                ids.append(confirmed.id)
                parts.append(f"{where}: {fmt(litry)} l {cite(confirmed.id)}")
        return ToolResult(
            summary=f"Odczyt zdjęcia {file} potwierdził {ctx.operator}: " + "; ".join(parts) + ".",
            data={"file": file, "confirmed": ids, "decision": "approved"},
            event_ids=ids,
        )

    def reject() -> ToolResult:
        ev = ctx.store.new_event(
            EventType.correction, REJECTED_READING,
            {"agregat_id": agregat, "odrzuca": result.event_ids, "odrzucil": ctx.operator, "decyzja": "rejected"},
            Source(file=file, locator=", ".join(e.source.locator for e in events)), ctx.operator,
        )
        return ToolResult(
            summary=f"Odczyt zdjęcia {file} odrzucony przez {ctx.operator} {cite(ev.id)}. Nic nie weszło do prognozy ani planu. "
            "Wpisz stany ręcznie albo zrób wyraźniejsze zdjęcie.",
            data={"file": file, "decision": "rejected", "event_id": ev.id},
            event_ids=[ev.id],
        )

    return Approval(
        title=f"Potwierdzić odczyt zdjęcia {name}?",
        text="\n".join(lines),
        details={
            "file": file, "agregat_id": agregat, "reading_event_ids": result.event_ids,
            "to_check": to_check, "warnings": result.data["warnings"],
        },
        on_allow=allow,
        on_reject=reject,
        allow_label="Potwierdź odczyt",
        reject_label="Odrzuć odczyt",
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


def _describe_event(ctx: ToolContext, event: Event, prov: Provenance | None = None) -> tuple[list[str], list[str]]:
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
        lines.append("  Pola, które nie wychodzą z placówki (np. ceny, obroty), pominięto.")
    ids = [event.id]
    if prov is not None:
        lines.append(f"  Skąd: {prov.words(event)}.")
        if conflict := prov.conflict(event.id):
            lines.append("  " + conflict)
            ids += [i for i in prov.fact(event.id)["event_ids"] if i not in ids]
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
    # Pochodzenie słowami tylko w gminie: placówka zna swoje dane, a mniejszy model placówki dostaje krótszy wynik.
    prov = Provenance(ctx.store) if ctx.node == GMINA else None
    for event in found[:_MAX_MATCHES]:
        more_lines, more_ids = _describe_event(ctx, event, prov)
        lines += more_lines
        ids += [i for i in more_ids if i not in ids]
    if len(found) > _MAX_MATCHES:
        lines.append(f"Pasuje jeszcze {len(found) - _MAX_MATCHES} zdarzeń; podaj id z cytatu, żeby zawęzić.")
    return ToolResult(summary="\n".join(lines), data={"matches": len(found)}, event_ids=ids)


_INGEST = Tool("ingest_source", "Wczytuje Excel węzła (karta placówki, stany stacji albo agregaty gminy) do dziennika zdarzeń.", SourceInput, _ingest, "read")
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

_PREVIEW = Tool(
    "preview_export", "Pokazuje, co dokładnie wyjdzie z placówki w pakiecie do gminy (tylko pola z białej listy).",
    NoInput, preview_tool, "read",
)
_EXPORT = Tool("export_bundle", "Zapisuje pakiet .golab dla gminy do var/outbox. Wymaga zgody właściciela.", NoInput, export_tool, "edit")

STATION_TOOLS = [_INGEST, _PREVIEW, _EXPORT, _AUDIT, _SHOW_SOURCE]

FACILITY_TOOLS = [
    _INGEST,
    Tool("facility_status", "Stan tej placówki z jej karty: czy jest prąd z sieci, czy działa lodówka i jaka jest temperatura, "
         "do kiedy wystarczą zapasy (np. chłód leków) i czego placówka potrzebuje.", NoInput, facility_status, "read"),
    _PREVIEW,
    _EXPORT,
    _AUDIT,
    _SHOW_SOURCE,
]

def _sourced(run: Callable[[ToolContext, Any], ToolResult]) -> Callable[[ToolContext, Any], ToolResult]:
    return lambda ctx, args: with_origin(ctx.store, run(ctx, args))


V2_TOOLS = [
    Tool("situation_overview", "Co jest teraz najpilniejsze w gminie: kolejka działań od przyczyn do skutków, z terminem, skutkiem i liczbą ludzi.",
         NoInput, _sourced(_situation), "read"),
    Tool("impact_analysis", "Skutki w grafie zależności: kiedy każda placówka traci funkcję i przez co. Z co_jesli: co jeszcze padnie "
         "i ilu ludzi to dotknie, gdy podane węzły (np. SUW-1) stracą prąd teraz.",
         ImpactInput, _impact, "read"),
    Tool("propose_operational_plan", "Liczy plan operacyjny dla całej gminy: kto komu wiezie agregat, paliwo albo wodę, którym pojazdem "
         "i którą trasą, oraz kurs patrolu. To tylko propozycja; zatwierdza ją approve_plan.",
         NoInput, _propose, "think"),
    # Ta sama nazwa co w MVP: w słowniku tools_for zastępuje approve_plan na jego miejscu.
    Tool("approve_plan", "Zatwierdza plan (operacyjny albo paliwowy). Wymaga zgody operatora gminy.", AnyPlanIdInput, _approve_any, "edit"),
    Tool("zaproponuj_trase_patrolu", "Trasa patrolu po pakiety do placówek bez świeżych danych: przystanki, godziny, drogi. "
         "Wysłanie patrolu wymaga zgody operatora gminy.", NoInput, propose_patrol_route, "edit"),
]


GMINA_TOOLS = [
    _INGEST,
    Tool("read_photo", "Czyta zdjęcie zeszytu agregatu lokalnym modelem wizyjnym i pokazuje odczyt do potwierdzenia. "
         "Wymaga zgody operatora gminy.", PhotoInput, _read_photo, "edit"),
    Tool("import_bundle", "Importuje pakiet .golab ze stacji do dziennika gminy.", BundleInput, import_tool, "edit"),
    Tool("find_blocked_resources", "Stacje, które mają paliwo, ale dystrybutor nie działa (zablokowany zasób).", NoInput,
         _sourced(lambda ctx, _: blocked_resources_report(ctx.store)), "search"),
    Tool("forecast_generators", "Agregaty krytyczne według czasu do wyczerpania paliwa (najpilniejsze pierwsze).", NoInput,
         _sourced(lambda ctx, _: forecast_generators(ctx.store)), "search"),
    Tool("facilities_status", "Stan placówek z pakietów: prąd, paliwo na stacji (ON, PB, dystrybutor), zapasy z ilością "
         "i terminem wyczerpania, potrzeby. Dla jednej placówki albo wszystkich.", NodeInput, municipality_status, "search"),
    Tool("advise", "Porady na teraz z kodu: co zrobić najpierw, dlaczego, co jeśli nic, na co uważać i czego nie wiemy.", NoInput,
         _sourced(lambda ctx, _: advise(ctx.store)), "think"),
    Tool("propose_fuel_plan", "Liczy plan: agregat mobilny na stację i kolejkę tankowania agregatów krytycznych.", PlanInput,
         lambda ctx, a: fuel_plan_report(ctx.store, a.hours), "think"),
    Tool("approve_plan", "Zatwierdza plan paliwowy. Wymaga zgody operatora gminy.", PlanIdInput, _approve, "edit"),
    Tool("record_delivery", "Zapisuje tankowanie agregatu według zatwierdzonego planu. Wymaga zgody operatora gminy.",
         DeliveryInput, _delivery, "edit"),
    Tool("fuel_ledger", "Ewidencja tankowań: kto ile zatankował, na czyje polecenie, porównanie z planem.", NoInput,
         lambda ctx, _: fuel_ledger(ctx.store), "read"),
    _AUDIT,
    _SHOW_SOURCE,
    Tool("explain_event", "Wyjaśnia jeden wpis dziennika (id z cytatu albo z „Wyjaśnij wpis ev:…”): co to jest, skąd wiemy, "
         "na ile pewne i co z tego wynika dla gminy. Bez id w pytaniu najpierw wywołaj facilities_status albo audit_log "
         "i weź id z ich pola „zrodla”.", ExplainInput, explain_event, "read"),
]


def _mcp_tools() -> list[Tool]:
    """Narzędzia z serwera MCP systemu klienta (GOLAB_MCP); każde wywołanie startuje serwer na chwilę."""
    if not (command := shlex.split(os.environ.get(MCP_ENV, ""))):
        return []

    def tool(spec: dict[str, Any]) -> Tool:
        def run(ctx: ToolContext, args: BaseModel) -> ToolResult:
            return call_once(command, spec["name"], args.model_dump(exclude_none=True), ctx.store, ctx.operator)
        return Tool(f"mcp_{spec['name']}", f"System klienta ({spec['server']}, przez MCP): {spec.get('description', '')}",
                    input_model(spec), run, "read")

    return [tool(spec) for spec in discover(command)]


def tools_for(node: str) -> dict[str, Tool]:
    if node == GMINA:
        # V2_TOOLS na końcu: ich approve_plan zastępuje w słowniku ten z MVP na tym samym miejscu.
        tools = GMINA_TOOLS + V2_TOOLS if os.environ.get(V2_TOOLS_ENV) == "1" else GMINA_TOOLS
    else:
        profile = profile_for(node)
        tools = (FACILITY_TOOLS if profile is not None and profile.typ != STATION_TYPE else STATION_TOOLS) + _mcp_tools()
    return {t.name: t for t in tools}


def operator_name() -> str:
    return os.environ.get("GOLAB_OPERATOR", "operator")
