"""Lista kroków tury dla Air (session/update plan). Treść kroków pisze kod, nie model."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Protocol

from golab.acp.tools import Approval, Tool
from golab.schemas import ToolResult

ALLOW, REJECT, CANCELLED = "allow", "reject", "cancelled"

# Operator pod presją czasu nie powinien czytać „propose_fuel_plan(hours=2.0)”.
_TITLES: dict[str, str] = {
    "ingest_source": "Wczytuję Excel {path}",
    "import_bundle": "Importuję pakiet {path}",
    "find_blocked_resources": "Szukam paliwa, którego nie da się wydać",
    "forecast_generators": "Liczę, kiedy agregatom skończy się paliwo",
    "advise": "Układam porady z danych",
    "facilities_status": "Sprawdzam stan placówek",
    "situation_overview": "Sprawdzam, co jest najpilniejsze",
    "impact_analysis": "Liczę skutki awarii",
    "propose_operational_plan": "Liczę plan operacyjny gminy",
    "propose_fuel_plan": "Liczę plan paliwowy ({hours:g} h)",
    "approve_plan": "Zatwierdzenie planu {plan_id}",
    "zaproponuj_trase_patrolu": "Liczę trasę patrolu po pakiety",
    "record_delivery": "Zapis tankowania {generator_id}: {liters:g} l",
    "fuel_ledger": "Sprawdzam ewidencję tankowań",
    "preview_export": "Pokazuję, co wyjdzie do gminy",
    "export_bundle": "Pakiet do gminy",
    "audit_log": "Sprawdzam czarną skrzynkę",
    "show_source": "Szukam źródła: {ref}",
    "explain_event": "Wyjaśniam wpis {ref}",
    "facility_status": "Sprawdzam stan placówki",
    "read_photo": "Czytam zdjęcie {path}",
}
_TITLE_DEFAULTS: dict[str, Any] = {"path": "węzła", "plan_id": "(ostatni zaproponowany)", "hours": 2.0}

FAILED = " – nie udało się"
THINK_FIRST = "Model analizuje pytanie"
THINK_NEXT = "Model czyta wyniki narzędzi"
ANSWERED = "Model napisał odpowiedź"
NO_ANSWER = " – model nie odpowiedział"
WAITING = "Czekam na zgodę operatora: {title}"
DECIDED = {
    ALLOW: "Operator zatwierdził: {title}",
    REJECT: "Operator odrzucił: {title}",
    CANCELLED: "Okno zgody zamknięte bez decyzji: {title}",
}
CHECK_AHEAD = "Sprawdzę cytaty [ev:…] w odpowiedzi"
CHECKING = "Sprawdzam cytaty [ev:…]"
CHECKED = "Cytaty [ev:…] sprawdzone: każda liczba ma źródło"
UNVERIFIED = "Cytaty [ev:…]: ⚠ odpowiedź niezweryfikowana, szczegóły pod odpowiedzią"


def tool_title(name: str, args: dict[str, Any]) -> str:
    template = _TITLES.get(name)
    if template is None:
        shown = ", ".join(f"{k}={v}" for k, v in args.items())
        return f"{name}({shown})"
    values = {**_TITLE_DEFAULTS, **{k: v for k, v in args.items() if v is not None}}
    try:
        return template.format(**values)
    except (KeyError, ValueError):
        # Model potrafi podać argument złego typu; tytuł nie może przez to wywrócić tury.
        return template.split(" {")[0].split(" (")[0]


class Emitter(Protocol):
    def tool_started(self, call_id: str, tool: Tool | None, name: str, args: dict[str, Any]) -> None: ...

    def tool_finished(self, call_id: str, result: ToolResult | None, error: str | None) -> None: ...

    def request_permission(self, call_id: str, approval: Approval) -> str:
        """Blokuje do decyzji operatora: ALLOW, REJECT albo CANCELLED."""
        ...


@dataclass
class Step:
    content: str
    status: str = "pending"  # pending / in_progress / completed, jak PlanEntry w ACP
    priority: str = "medium"


class TurnPlan:
    """Emitter tury, który przy okazji prowadzi listę kroków: narzędzia i zgody w kolejności, sprawdzenie cytatów na końcu."""

    def __init__(self, emit: Emitter, send: Callable[[list[Step]], None] | None) -> None:
        self._emit, self._send = emit, send
        self._check = Step(CHECK_AHEAD, priority="high")
        self.steps: list[Step] = [self._check]
        self._open: dict[str, Step] = {}

    def _push(self) -> None:
        if self._send is not None:
            # ACP: klient za każdym razem zastępuje całą listę, więc wysyłamy wszystkie kroki.
            self._send([replace(s) for s in self.steps])

    def _add(self, content: str, priority: str = "medium") -> Step:
        step = Step(content, "in_progress", priority)
        self.steps.insert(len(self.steps) - 1, step)
        self._push()
        return step

    def _done(self, step: Step, content: str) -> None:
        step.content, step.status = content, "completed"
        self._push()

    def tool_started(self, call_id: str, tool: Tool | None, name: str, args: dict[str, Any]) -> None:
        self._open[call_id] = self._add(tool_title(name, args))
        self._emit.tool_started(call_id, tool, name, args)

    def tool_finished(self, call_id: str, result: ToolResult | None, error: str | None) -> None:
        self._emit.tool_finished(call_id, result, error)
        step = self._open.pop(call_id)
        self._done(step, step.content + FAILED if error is not None else step.content)

    def request_permission(self, call_id: str, approval: Approval) -> str:
        step = self._add(WAITING.format(title=approval.title), priority="high")
        decision = self._emit.request_permission(call_id, approval)
        self._done(step, DECIDED.get(decision, DECIDED[CANCELLED]).format(title=approval.title))
        return decision

    def thinking(self, first: bool) -> Step:
        # Narzędzia trwają milisekundy, a czas tury to głównie model: bez tego kroku lista byłaby pusta, zanim cokolwiek się stanie.
        return self._add(THINK_FIRST if first else THINK_NEXT)

    def thought(self, step: Step, *, answered: bool = False, failed: bool = False) -> None:
        self._done(step, step.content + NO_ANSWER if failed else ANSWERED if answered else step.content)

    def checking(self) -> None:
        self._check.content, self._check.status = CHECKING, "in_progress"
        self._push()

    def checked(self, verified: bool) -> None:
        self._done(self._check, CHECKED if verified else UNVERIFIED)
