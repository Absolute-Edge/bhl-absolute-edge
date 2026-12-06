"""Pętla agenta: prompt → LLM → narzędzia → … (najwyżej MAX_STEPS kroków) → odpowiedź sprawdzona walidatorem cytatów."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import ValidationError

from golab.acp.plan import ALLOW, CANCELLED, REJECT, Emitter, Step, TurnPlan, tool_title
from golab.acp.tools import Approval, Tool, ToolContext, ToolError, node_source
from golab.audit.citations import finalize_answer, numbers_in
from golab.events.origin import REGISTER_SUFFIXES
from golab.ingest.excel import source_file
from golab.llm.client import LLM, LLMBadOutput, LLMTimeout, LLMUnavailable, Reply
from golab.schemas import ToolResult

log = logging.getLogger("golab.acp.loop")

MAX_STEPS = 6
_MAX_DATA_CHARS = 2000

SYSTEM_PROMPT = """Jesteś GołąbAI, asystentem węzła „{node}” w kryzysie: nie ma prądu ani internetu.
Rozmawiasz z operatorem pod presją czasu. Odpowiadaj po polsku, krótko.

Zasady:
- Każdą liczbę przepisz dokładnie tak, jak jest w wyniku narzędzia (np. 8000 l, nie „8 tys.”).
  Niczego nie licz, nie zaokrąglaj i nie szacuj sam.
- Po każdym zdaniu z danymi dopisz źródło skopiowane z pola „zrodla” wyniku, w nawiasie kwadratowym,
  np. [ev:XXXXXXXX]. Kilka źródeł to kilka nawiasów: [ev:XXXXXXXX] [ev:YYYYYYYY], nigdy [ev:XXXXXXXX, ev:YYYYYYYY].
  Gdy „zrodla” są puste, nie dopisuj żadnego cytatu.
- Nazwy pól, agregatów i planów przepisuj bez zmian. ON to olej napędowy, PB to benzyna.
- Plan z propose_fuel_plan jest tylko propozycją (status proposed). Nigdy nie pisz, że jest zatwierdzony,
  dopóki approve_plan nie zwróci zatwierdzenia. approve_plan i export_bundle wołaj tylko, gdy operator o to prosi.
- approve_plan, export_bundle, record_delivery i import_bundle otwierają operatorowi okno zgody, więc nie pytaj o zgodę w czacie,
  tylko wywołaj narzędzie. Po odmowie powiedz, co się stało i co można zrobić dalej.
- Nigdy nie pisz, że coś zapisano, wysłano, zaimportowano albo zatwierdzono, jeśli narzędzie nie zwróciło
  tego w tej turze. Tankowanie zgłoszone przez operatora zapisuj przez record_delivery.
- Na każde pytanie o stan, prognozę, plan albo ewidencję wywołaj narzędzie w tej turze, nawet jeśli
  podobna odpowiedź padła wcześniej w rozmowie. Nie odpowiadaj z pamięci rozmowy.
- Gdy brakuje danych, wywołaj narzędzie. Jeśli narzędzie zwróci brak danych, najpierw sam wywołaj
  ingest_source (wczytuje Excel tego węzła) i powtórz pierwsze narzędzie. Jeśli dalej brak danych,
  powiedz, czego brakuje (np. pakietu ze stacji), zamiast zgadywać.
- Pytanie „skąd ta liczba?” albo „skąd wiadomo?” to show_source (id z cytatu albo sama liczba).
  Pytanie „co się działo?”, „kto zatwierdził?”, „co wysłano?” albo „co wysłaliśmy?” to audit_log.
  Pytanie, co wyjdzie albo czy jakieś pole (np. ceny) wyjdzie do gminy, to preview_export.
- Nie pokazuj rozumowania, tylko wynik.

Układ odpowiedzi: zacznij od „**Wniosek:**” i 1–2 zdań z odpowiedzią (a jeśli trzeba działać, co zrobić). Potem krótka lista
z liczbami z wyniku narzędzia. Czas do wyczerpania paliwa przepisuj razem z zakresem, tak jak jest w wyniku.
Nie pisz sekcji „Źródła”: system dopisze ją sam."""
# Tylko dla placówek: ta sama linia we wspólnym prompcie sprawiała, że model stacji przestawał wołać preview_export.
# Miejsce w liście zasad wybrane pomiarem na qwen3.5:4b (#156); na końcu promptu model częściej odpowiadał bez narzędzia.
_PREVIEW_RULE = "  Pytanie, co wyjdzie albo czy jakieś pole (np. ceny) wyjdzie do gminy, to preview_export.\n"
FACILITY_HINT = (
    "  Pytanie o stan tej placówki (czy jest prąd, lodówka, temperatura, do kiedy wystarczy chłód, czego potrzebujemy) "
    "to facility_status.\n"
)
ADVISE_HINT = (
    "  Pytanie „co mam zrobić (np. w ciągu godziny)?”, „na co uważać?” albo „czego nie wiemy?” to advise. Odpowiedź ułóż w sekcjach "
    "**Wniosek:**, **Działania:** (porady z wyniku advise w tej samej kolejności) i **Czego nie wiemy:**.\n"
    "  Gdy wynik narzędzia nie mówi o tym, o co pyta operator (np. pyta o łóżka, a wynik jest o paliwie), odpowiedz „?” "
    "i napisz, że nie mamy tych danych. Nie podawaj wtedy żadnej liczby.\n"
)
FACILITIES_HINT = (
    "  Pytanie o stan albo zapasy placówki (np. ile paliwa ma stacja Orlik, czy apteka ma prąd) to facilities_status "
    "z nazwą placówki w polu node.\n"
)
EXPLAIN_HINT = (
    "  Pytanie „skąd wiadomo, że …?” o placówkę bez id wpisu: najpierw facilities_status z nazwą placówki, potem explain_event "
    "z id z pola „zrodla” jej wyniku. Nie wymyślaj id.\n"
    "  Prośba „wyjaśnij wpis ev:…” to explain_event z tym id. Odpowiedz w 2–3 zdaniach, bez „**Wniosek:**” i bez listy: "
    "co to znaczy, skąd to wiemy i na ile to pewne (pochodzenie przepisz z linii „Skąd”), co z tego wynika dla gminy. "
    "Przy sprzecznych meldunkach podaj obie wartości i tę, którą przyjęliśmy.\n"
)
_LAYOUT = "Układ odpowiedzi: "
EXPLAIN_LAYOUT = ("Po explain_event napisz tylko 2–3 zwykłe zdania (bez „**Wniosek:**”, nagłówków i listy) z cytatem [ev:…]. "
                  "Układ każdej innej odpowiedzi: ")
HINTS = {"facility_status": FACILITY_HINT, "facilities_status": FACILITIES_HINT, "advise": ADVISE_HINT,
         "explain_event": EXPLAIN_HINT}

NO_DECISION = "Okno zgody zamknięto bez decyzji. Nic nie zostało wykonane."
NO_SOURCES = "brak – nie dopisuj żadnego cytatu [ev:...]"
NO_TOOL = (
    "Odpowiedziałeś bez wywołania narzędzia w tej turze. Wywołaj teraz właściwe narzędzie (np. audit_log na pytanie, "
    "co się działo; show_source na pytanie, skąd liczba) i odpowiedz tylko na podstawie jego wyniku."
)
OLD_RESULT = "Wynik z poprzedniej tury. Przy nowym pytaniu wywołaj narzędzie ponownie."
STEP_LIMIT = "Osiągnięto limit kroków. Odpowiedz teraz na podstawie dotychczasowych wyników narzędzi."
BAD_OUTPUT = (
    "Twoje ostatnie wywołanie narzędzia miało niepoprawny format i nie zostało wykonane. Wywołaj narzędzie jeszcze raz: "
    "nazwa z listy narzędzi, argumenty jako poprawny JSON."
)
TEMPLATE_NOTE = "poniżej są wyniki narzędzi z tej tury, bez komentarza modelu"
_CITATION = re.compile(r"\s*\[ev:[^\]]*\]")
_MODEL_SOURCES = re.compile(r"^[ \t#*_]*źródła\b.*", re.M | re.S | re.I)


class BlackBoxLike(Protocol):
    def prompt(self, session: str, text: str) -> int: ...

    def call_tool(self, session: str, name: str, fn: Any, args: dict[str, Any]) -> Any: ...

    def permission_request(self, session: str, title: str, details: dict[str, Any] | None = None) -> int: ...

    def permission_decision(self, session: str, title: str, decision: str, operator: str) -> int: ...

    def response(self, session: str, text: str, verified: bool, problems: list[str] | None = None) -> int: ...


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    title: str
    ms: int
    error: str | None = None


@dataclass
class TurnResult:
    text: str
    stop_reason: str
    results: list[ToolResult] = field(default_factory=list)
    verified: bool = False
    reply: str = ""  # sama odpowiedź modelu, bez stopki ze źródłami: do historii rozmowy
    history: list[dict[str, Any]] = field(default_factory=list)
    calls: list[ToolCall] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    cited_ids: list[str] = field(default_factory=list)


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


def _own_source_loaded(ctx: ToolContext) -> bool:
    # Bez --source węzeł z wczytanym już własnym Excelem (np. laptop B z danymi v2) nie dostaje domyślnego pliku MVP:
    # agregaty z data/gmina nadpisywały agregaty v2.
    if ctx.source is None and any(
        Path(e.source.file).suffix.lower() in REGISTER_SUFFIXES for e in ctx.store.all(node=ctx.node) if e.source and e.source.file
    ):
        return True
    path = ctx.root / node_source(ctx)
    if not path.is_file():
        return True
    source = source_file(path, ctx.root)
    return any(e.source.file == source for e in ctx.store.all(node=ctx.node))


def _without_sources(reply: str) -> str:
    # Model dopisywał własne „Źródła: [ev:…]”, a sekcję z plikiem i komórką i tak dokleja finalize_answer.
    m = _MODEL_SOURCES.search(reply)
    return reply[: m.start()].rstrip() if m and m.start() > 0 else reply


def _history_entry(text: str, called: list[tuple[str, dict[str, Any]]], reply: str, verified: bool) -> list[dict[str, Any]]:
    # Pełne poprzednie odpowiedzi uczyły model odpowiadać bez narzędzi (naśladował „Wniosek … [ev:…]”),
    # więc zostaje ślad wywołań bez nieaktualnych wyników i tylko pierwsze zdanie odpowiedzi, bez cytatów.
    # Odpowiedź odrzuconą przez walidator pomijamy: jej „brak danych” model powtarzał w kolejnych turach.
    entry: list[dict[str, Any]] = [{"role": "user", "content": text}]
    if not called:
        return entry + [{"role": "assistant", "content": reply}]
    names = [n for n, _ in called]
    entry.append({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in called]})
    entry += [{"role": "tool", "tool_name": n, "content": OLD_RESULT} for n in names]
    first = _CITATION.sub("", reply.split("\n", 1)[0]).strip() if verified else ""
    return entry + [{"role": "assistant", "content": first or f"Odpowiedziałem na podstawie wyniku {', '.join(names)}."}]


def _chat_step(llm: LLM, messages: list[dict[str, Any]], schemas: list[dict[str, Any]]) -> Reply:
    # Model 4B czasem psuje JSON wywołania narzędzia; jedna ponowna próba z podpowiedzią zwykle wystarcza.
    try:
        return llm.chat(messages, schemas)
    except LLMBadOutput as exc:
        log.warning("niepoprawne wywołanie narzędzia, ponawiam: %s", exc)
        return llm.chat([*messages, {"role": "user", "content": BAD_OUTPUT}], schemas)


def _failure_reason(exc: LLMUnavailable | None) -> str:
    # Bez liczb: tekst idzie przez walidator cytatów, a „300 s” byłoby liczbą bez źródła.
    if isinstance(exc, LLMTimeout):
        return "model nie odpowiedział na czas"
    if isinstance(exc, LLMBadOutput):
        return "model dwa razy zwrócił wywołanie narzędzia, którego nie da się odczytać"
    if exc is not None:
        return "model przestał odpowiadać"
    return "model nie zwrócił tekstu odpowiedzi"


def _template(results: list[ToolResult], reason: str) -> str:
    """Odpowiedź złożona w kodzie z wyników narzędzi, gdy model zawiódł w trakcie tury."""
    body = "\n\n".join(r.summary for r in results) or "Narzędzia nie zwróciły wyników. Zadaj pytanie jeszcze raz."
    return f"**Wniosek:** {reason}, więc {TEMPLATE_NOTE}.\n\n{body}"


def _system_prompt(ctx: ToolContext, tools: dict[str, Tool]) -> str:
    hints = "".join(hint for name, hint in HINTS.items() if name in tools)
    prompt = SYSTEM_PROMPT.format(node=ctx.node).replace(_PREVIEW_RULE, _PREVIEW_RULE + hints)
    # Sama podpowiedź nie wystarczała: Bielik przy „Wyjaśnij” trzymał się układu „Wniosek + lista” z końca promptu.
    return prompt.replace(_LAYOUT, EXPLAIN_LAYOUT) if "explain_event" in tools else prompt


def _claims_data(reply: str, allowed: list[float]) -> bool:
    return "[ev:" in reply or any(n not in allowed for n in numbers_in(reply))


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
    on_plan: Callable[[list[Step]], None] | None = None,
    forced: tuple[str, dict[str, Any]] | None = None,
) -> TurnResult:
    """`forced`: narzędzie wywołane przez kod zaraz po pytaniu, jakby wybrał je model (np. explain_event dla „Wyjaśnij”)."""
    cancelled = cancelled or threading.Event()
    emit = plan = TurnPlan(emit, on_plan)
    schemas = [t.schema() for t in tools.values()]
    messages: list[dict[str, Any]] = [{"role": "system", "content": _system_prompt(ctx, tools)}, *history]
    results: list[ToolResult] = []
    calls: list[ToolCall] = []
    box.prompt(session, text)

    def call(name: str, args: dict[str, Any], *, show_model: bool = True) -> None:
        tool = tools.get(name)
        call_id = f"{name}-{uuid.uuid4().hex[:8]}"
        emit.tool_started(call_id, tool, name, args)
        started = time.perf_counter()
        result, error = _execute(tool, name, args, call_id, ctx, box, session, emit)
        calls.append(ToolCall(name, args, tool_title(name, args), round((time.perf_counter() - started) * 1000), error))
        emit.tool_finished(call_id, result, error)
        if result is not None:
            results.append(result)
        if show_model:
            messages.append(_tool_message(name, result, error))

    # Model potrafił odpowiedzieć „brak danych” zamiast sięgnąć po Excel własnego węzła, więc wczytuje go kod.
    # Wynik nie trafia do rozmowy: model brał go za wykonanie prośby i nie wołał już właściwego narzędzia.
    if "ingest_source" in tools and not _own_source_loaded(ctx):
        call("ingest_source", {}, show_model=False)
    messages.append({"role": "user", "content": text})
    preloaded = len(results)
    called: list[tuple[str, dict[str, Any]]] = []
    if forced is not None:
        messages.append({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": forced[0], "arguments": forced[1]}}]})
        called.append(forced)
        call(*forced)

    def ask(chat: Callable[[], Reply]) -> Reply:
        step = plan.thinking(first=len(results) == preloaded)
        try:
            out = chat()
        except LLMUnavailable:
            plan.thought(step, failed=True)
            raise
        plan.thought(step, answered=not out.tool_calls)
        return out

    allowed = numbers_in(text)
    nudged = False
    stop_reason = "end_turn"
    failure: LLMUnavailable | None = None
    reply = Reply("")
    try:
        for _ in range(MAX_STEPS):
            if cancelled.is_set():
                return TurnResult("", "cancelled", results, calls=calls)
            reply = ask(lambda: _chat_step(llm, messages, schemas))
            if not reply.tool_calls:
                # Z historią model odpowiadał z pamięci rozmowy: zmyślał liczby i cytaty albo pisał „brak wpisów” bez audit_log.
                if not nudged and len(results) == preloaded and (history or _claims_data(reply.content, allowed)):
                    nudged = True
                    messages += [{"role": "assistant", "content": reply.content}, {"role": "user", "content": NO_TOOL}]
                    continue
                break
            messages.append(
                {
                    "role": "assistant",
                    "content": reply.content,
                    "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}} for c in reply.tool_calls],
                }
            )
            for c in reply.tool_calls:
                if cancelled.is_set():
                    return TurnResult("", "cancelled", results, calls=calls)
                called.append((c.name, c.arguments))
                call(c.name, c.arguments)
        else:
            stop_reason = "max_turn_requests"
            reply = ask(lambda: llm.chat([*messages, {"role": "user", "content": STEP_LIMIT}]))
    except LLMUnavailable as exc:
        # Bez wyników narzędzi nie ma z czego złożyć odpowiedzi: serwer pokaże operatorowi sam komunikat błędu.
        if len(results) == preloaded:
            raise
        log.warning("model zawiódł w trakcie tury: %s", exc)
        failure = exc

    first = _without_sources(reply.content)
    from_template = failure is not None or not first.strip()
    if from_template:
        first = _template(results[preloaded:] or results, _failure_reason(failure))
    last = [first]

    def generate(feedback: str | None) -> str:
        if feedback is not None and not from_template:
            try:
                fixed = llm.chat([*messages, {"role": "assistant", "content": first}, {"role": "user", "content": feedback}]).content
            except LLMUnavailable as exc:
                log.warning("poprawka odpowiedzi nie powiodła się: %s", exc)
                return last[-1]
            last.append(_without_sources(fixed))
        return last[-1]

    if cancelled.is_set():
        return TurnResult("", "cancelled", results, calls=calls)
    plan.checking()
    # Liczby wpisane przez operatora (np. „zatankowali 120 l”) też są znanym źródłem, nie halucynacją.
    # Odpowiedź oparta tylko na narzędziach, które zwróciły błąd, musi cytować źródło albo mówić „brak danych” (#224).
    answer = finalize_answer(generate, results, ctx.store, allowed=allowed, tool_errors=[c.error for c in calls if c.error])
    if cancelled.is_set():
        return TurnResult("", "cancelled", results, calls=calls)
    plan.checked(answer.verified)
    box.response(session, answer.text, answer.verified, answer.problems)
    reply_text = last[-1].strip()
    # Szablonu nie dajemy do historii: model zacząłby go naśladować zamiast wołać narzędzia.
    entry = _history_entry(text, called, "" if from_template else reply_text, answer.verified and not from_template)
    return TurnResult(answer.text, stop_reason, results, answer.verified, reply_text, entry, calls, answer.problems, answer.cited_ids)
