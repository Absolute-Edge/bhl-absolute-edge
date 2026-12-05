"""Pętla agenta: prompt → LLM → narzędzia → … (najwyżej MAX_STEPS kroków) → odpowiedź sprawdzona walidatorem cytatów."""

from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import ValidationError

from golab.acp.tools import Approval, Tool, ToolContext, ToolError
from golab.audit.citations import finalize_answer, numbers_in
from golab.llm.client import LLM
from golab.schemas import ToolResult

log = logging.getLogger("golab.acp.loop")

MAX_STEPS = 6
_MAX_DATA_CHARS = 2000

SYSTEM_PROMPT = """Jesteś GołąbAI, asystentem węzła „{node}” w kryzysie: nie ma prądu ani internetu.
Rozmawiasz z operatorem pod presją czasu. Odpowiadaj po polsku, krótko: 1–5 zdań albo krótka lista.

Zasady:
- Każdą liczbę przepisz dokładnie tak, jak jest w wyniku narzędzia (np. 8000 l, nie „8 tys.”).
  Niczego nie licz, nie zaokrąglaj i nie szacuj sam.
- Po każdym zdaniu z danymi dopisz źródło skopiowane z pola „zrodla” wyniku, w nawiasie kwadratowym,
  np. [ev:276c154d]. Kilka źródeł to kilka nawiasów: [ev:276c154d] [ev:d615e8bc], nigdy [ev:276c154d, ev:d615e8bc].
  Gdy „zrodla” są puste, nie dopisuj żadnego cytatu.
- Nazwy pól, agregatów i planów przepisuj bez zmian. ON to olej napędowy, PB to benzyna.
- Plan z propose_fuel_plan jest tylko propozycją (status proposed). Nigdy nie pisz, że jest zatwierdzony,
  dopóki approve_plan nie zwróci zatwierdzenia. approve_plan i export_bundle otwierają operatorowi okno zgody:
  wołaj je tylko, gdy operator o to prosi. Po odmowie powiedz, co się stało i co można zrobić dalej.
- Gdy brakuje danych, wywołaj narzędzie. Jeśli narzędzie zwróci brak danych, najpierw sam wywołaj
  ingest_source (wczytuje Excel tego węzła) i powtórz pierwsze narzędzie. Jeśli dalej brak danych,
  powiedz, czego brakuje (np. pakietu ze stacji), zamiast zgadywać.
- Nie pokazuj rozumowania, tylko wynik."""

ALLOW, REJECT, CANCELLED = "allow", "reject", "cancelled"
NO_DECISION = "Okno zgody zamknięto bez decyzji. Nic nie zostało wykonane."
NO_SOURCES = "brak – nie dopisuj żadnego cytatu [ev:...]"
STEP_LIMIT = "Osiągnięto limit kroków. Odpowiedz teraz na podstawie dotychczasowych wyników narzędzi."


class Emitter(Protocol):
    def tool_started(self, call_id: str, tool: Tool | None, name: str, args: dict[str, Any]) -> None: ...

    def tool_finished(self, call_id: str, result: ToolResult | None, error: str | None) -> None: ...

    def request_permission(self, call_id: str, approval: Approval) -> str:
        """Blokuje do decyzji operatora: ALLOW, REJECT albo CANCELLED."""
        ...


class BlackBoxLike(Protocol):
    def prompt(self, session: str, text: str) -> int: ...

    def call_tool(self, session: str, name: str, fn: Any, args: dict[str, Any]) -> Any: ...

    def permission_request(self, session: str, title: str, details: dict[str, Any] | None = None) -> int: ...

    def permission_decision(self, session: str, title: str, decision: str, operator: str) -> int: ...

    def response(self, session: str, text: str, verified: bool, problems: list[str] | None = None) -> int: ...


@dataclass
class TurnResult:
    text: str
    stop_reason: str
    results: list[ToolResult] = field(default_factory=list)
    verified: bool = False


def _tool_message(name: str, result: ToolResult | None, error: str | None) -> dict[str, Any]:
    if error is not None:
        payload: dict[str, Any] = {"blad": error}
    else:
        data = json.dumps(result.data, ensure_ascii=False, default=str)
        payload = {
            "wynik": result.summary,
            "dane": data if len(data) <= _MAX_DATA_CHARS else data[:_MAX_DATA_CHARS] + "…",
            # Pusta lista skłaniała model do zmyślania cytatów w rodzaju [ev:wynik].
            "zrodla": [f"ev:{eid[:8]}" for eid in result.event_ids] or NO_SOURCES,
        }
    return {"role": "tool", "tool_name": name, "content": json.dumps(payload, ensure_ascii=False)}


class _NoDecision(Exception):
    pass


def _ask(approval: Approval, call_id: str, ctx: ToolContext, box: BlackBoxLike, session: str, emit: Emitter) -> ToolResult:
    box.permission_request(session, approval.title, approval.details)
    decision = emit.request_permission(call_id, approval)
    box.permission_decision(session, approval.title, decision, ctx.operator)
    if decision == ALLOW:
        return approval.on_allow()
    if decision == REJECT:
        return approval.on_reject()
    raise _NoDecision


def _execute(
    tool: Tool | None, name: str, args: dict[str, Any], call_id: str, ctx: ToolContext, box: BlackBoxLike, session: str, emit: Emitter
) -> tuple[ToolResult | None, str | None]:
    if tool is None:
        return None, f"Nie ma narzędzia {name}."

    def run(**_: Any) -> ToolResult:
        out = tool.run(ctx, parsed)
        return _ask(out, call_id, ctx, box, session, emit) if isinstance(out, Approval) else out

    try:
        parsed = tool.input.model_validate(args)
        return box.call_tool(session, name, run, args), None
    except _NoDecision:
        return None, NO_DECISION
    except ValidationError as exc:
        return None, f"Złe argumenty dla {name}: " + "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
    except (ToolError, ValueError, OSError) as exc:
        return None, str(exc)
    except Exception as exc:
        log.exception("narzędzie %s padło", name)
        return None, f"Narzędzie {name} zgłosiło błąd: {type(exc).__name__}: {exc}"


def run_turn(
    llm: LLM,
    tools: dict[str, Tool],
    ctx: ToolContext,
    box: BlackBoxLike,
    session: str,
    history: list[dict[str, Any]],
    text: str,
    emit: Emitter,
    cancelled: threading.Event | None = None,
) -> TurnResult:
    cancelled = cancelled or threading.Event()
    schemas = [t.schema() for t in tools.values()]
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT.format(node=ctx.node)},
        *history,
        {"role": "user", "content": text},
    ]
    results: list[ToolResult] = []
    box.prompt(session, text)

    for _ in range(MAX_STEPS):
        if cancelled.is_set():
            return TurnResult("", "cancelled", results)
        reply = llm.chat(messages, schemas)
        if not reply.tool_calls:
            break
        messages.append(
            {
                "role": "assistant",
                "content": reply.content,
                "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}} for c in reply.tool_calls],
            }
        )
        for call in reply.tool_calls:
            if cancelled.is_set():
                return TurnResult("", "cancelled", results)
            tool = tools.get(call.name)
            call_id = f"{call.name}-{uuid.uuid4().hex[:8]}"
            emit.tool_started(call_id, tool, call.name, call.arguments)
            result, error = _execute(tool, call.name, call.arguments, call_id, ctx, box, session, emit)
            emit.tool_finished(call_id, result, error)
            if result is not None:
                results.append(result)
            messages.append(_tool_message(call.name, result, error))
    else:
        reply = llm.chat([*messages, {"role": "user", "content": STEP_LIMIT}])

    first = reply.content

    def generate(feedback: str | None) -> str:
        if feedback is None:
            return first
        return llm.chat([*messages, {"role": "assistant", "content": first}, {"role": "user", "content": feedback}]).content

    # Liczby wpisane przez operatora (np. „zatankowali 120 l”) też są znanym źródłem, nie halucynacją.
    answer = finalize_answer(generate, results, ctx.store, allowed=numbers_in(text))
    box.response(session, answer.text, answer.verified, answer.problems)
    return TurnResult(answer.text, "end_turn", results, answer.verified)
