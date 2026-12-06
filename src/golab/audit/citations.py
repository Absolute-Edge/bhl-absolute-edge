"""Walidator cytatów: każda liczba w odpowiedzi musi pochodzić z wyników narzędzi tej tury,
a każde `[ev:<id8>]` musi wskazywać zdarzenie zwrócone przez narzędzia tej tury. W zdaniu z cytatem liczba musi
pochodzić z cytowanego zdarzenia albo z wyniku narzędzia, które je zwróciło („DPS ma 8000 l [ev:<P3>]” nie przejdzie).
Przy błędzie jedna próba poprawy, potem dopisek „⚠ niezweryfikowane”.

Wpięcie w pętlę agenta (#6/#14):
    answer = finalize_answer(lambda feedback: llm(messages, feedback), tool_results, store, allowed=numbers_in(prompt))
    box.response(session, answer.text, answer.verified, answer.problems)
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from golab.schemas import Event, ToolResult

# Każdy znacznik [ev:...] jest cytatem; poprawny tylko z prefiksem hex id (≥ 4 znaki).
# Pseudo-cytaty modelu („[ev:brak danych]”, „[ev:wynik]”) trafiają do unknown_refs.
_REF = re.compile(r"\[ev:([^\]\n]*)\]")
_HEX_ID = re.compile(r"[0-9a-fA-F]{4,64}")
# Kilka cytatów w jednym nawiasie: [ev:e8691c1c, ev:d615e8bc] albo [ev:e8691c1c; d615e8bc].
_REF_SEP = re.compile(r"[,;]\s*(?:ev:)?")
# Liczba nie może być doklejona do litery ani myślnika (AGR-P3, PLAN-e447cd86). Tysiące mogą mieć spację: „8 000”.
_NUM = re.compile(r"(?<![\w.,\-])-?(?:\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[.,]\d+)?(?![\w])|(?<=\s)-\d+(?:[.,]\d+)?(?![\w])")
# Numeracja listy („1. ”, „2) ”) na początku linii to nie fakt.
_ORDINAL = re.compile(r"(?m)^\s*\d+[.)]\s")
_EPS = 1e-6
# Twierdzenie = zdanie albo linia. Liczby dziesiętne („3.75”) nie mają spacji po kropce, więc ich nie tniemy.
_CLAIM_SPLIT = re.compile(r"\n+|(?<=[.!?])\s+")
_ONLY_PUNCT = re.compile(r"[\s.,;:()\-–]+")
# Odpowiedź „nie wiem” nie stwierdza faktu, więc nie potrzebuje źródła (#224).
_NO_DATA = re.compile(r"brak (danych|informacji|wpisów)|nie (mam|ma|znalazłem|znaleziono) (żadnych )?(danych|informacji|wpisów)|nie wiem", re.I)
UNCITED = "brak źródła: narzędzie zwróciło błąd, a odpowiedź nie cytuje żadnego [ev:…]"


def _to_float(raw: str) -> float:
    return float(raw.replace(" ", "").replace("\u00a0", "").replace(",", "."))


def _numbers_raw(text: str) -> list[tuple[str, float]]:
    text = _ORDINAL.sub(" ", _REF.sub(" ", text))
    return [(m.group(0), _to_float(m.group(0))) for m in _NUM.finditer(text)]


def numbers_in(text: str) -> list[float]:
    """Liczby w tekście (bez numeracji list i identyfikatorów zdarzeń)."""
    return [v for _, v in _numbers_raw(text)]


def _numbers_in_data(obj: Any) -> Iterable[float]:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        yield float(obj)
    elif isinstance(obj, str):
        yield from numbers_in(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _numbers_in_data(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _numbers_in_data(v)


def known_numbers(results: Iterable[ToolResult]) -> set[float]:
    nums: set[float] = set()
    for r in results:
        nums.update(round(n, 6) for n in numbers_in(r.summary))
        nums.update(round(n, 6) for n in _numbers_in_data(r.data))
    return nums


def _is_known(value: float, known: set[float]) -> bool:
    return any(abs(value - k) < _EPS for k in known)


@dataclass
class Validation:
    ok: bool
    unknown_numbers: list[str] = field(default_factory=list)
    unknown_refs: list[str] = field(default_factory=list)
    cited_ids: list[str] = field(default_factory=list)
    # Zdarzenia istniejące w bazie, ale niezwrócone przez narzędzia tej tury (np. stary stan z pamięci rozmowy).
    foreign_refs: list[str] = field(default_factory=list)
    # Liczby obecne w wynikach tury, ale nie w źródle zacytowanym w tym samym zdaniu.
    misattributed: list[str] = field(default_factory=list)
    # Odpowiedź stwierdza fakt, a narzędzia tury nie zwróciły żadnego zdarzenia (np. zwróciły błąd, #224).
    uncited: bool = False

    @property
    def problems(self) -> list[str]:
        return (
            self.unknown_numbers
            + [f"ev:{r}" for r in self.unknown_refs]
            + [f"ev:{r} spoza tej tury" for r in self.foreign_refs]
            + self.misattributed
            + ([UNCITED] if self.uncited else [])
        )


def _refs(text: str) -> list[str]:
    return [part.strip() for m in _REF.finditer(text) for part in _REF_SEP.split(m.group(1))]


def _match(raw: str, ids: Iterable[str]) -> str | None:
    if not _HEX_ID.fullmatch(raw):
        return None
    prefix = raw.lower()
    return next((eid for eid in ids if eid.startswith(prefix)), None)


def _claims(text: str) -> list[str]:
    """Zdania i linie; sam cytat w osobnej linii („…8000 l.\n[ev:x]”) należy do zdania przed nim."""
    claims: list[str] = []
    for part in _CLAIM_SPLIT.split(text):
        if not part.strip():
            continue
        if claims and not _ONLY_PUNCT.sub("", _REF.sub("", part)):
            claims[-1] += " " + part
        else:
            claims.append(part)
    return claims


def _short(claim: str, limit: int = 60) -> str:
    flat = " ".join(claim.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


class _Turn:
    """Co narzędzia tej tury pokazały modelowi: id zdarzeń (także cytowane w summary) i liczby każdego wyniku."""

    def __init__(self, results: list[ToolResult], store) -> None:
        self.store = store
        self.all_ids = [e.id for e in store.all()]
        self.results = [(r, set(r.event_ids) | {m for raw in _refs(r.summary) if (m := _match(raw, self.all_ids))}) for r in results]
        self.ids = set().union(*(ids for _, ids in self.results))

    def numbers_for(self, event_id: str) -> set[float]:
        ev = self.store.get(event_id)
        nums = {round(n, 6) for n in _numbers_in_data(ev.value)} if ev is not None else set()
        return nums.union(*(known_numbers([r]) for r, ids in self.results if event_id in ids))


def _states_no_data(text: str) -> bool:
    return not _ONLY_PUNCT.sub("", text.replace("?", "")) or bool(_NO_DATA.search(text))


def validate_answer(
    text: str, results: Iterable[ToolResult], store, allowed: Iterable[float] = (), tool_errors: Iterable[str] = ()
) -> Validation:
    """`tool_errors`: błędy narzędzi z tej tury; odpowiedź oparta tylko na nich musi cytować źródło albo mówić „brak danych”."""
    results = list(results)
    operator = {round(float(a), 6) for a in allowed}
    known = known_numbers(results) | operator
    turn = _Turn(results, store)
    v = Validation(ok=False)
    for claim in _claims(text):
        sources = []
        for raw in _refs(claim):
            if (eid := _match(raw, turn.ids)) is not None:
                sources.append(eid)
            elif (eid := _match(raw, turn.all_ids)) is not None:
                if raw not in v.foreign_refs:
                    v.foreign_refs.append(raw)
            elif raw not in v.unknown_refs:
                v.unknown_refs.append(raw)
                continue
            if eid not in v.cited_ids:
                v.cited_ids.append(eid)
        for raw, value in _numbers_raw(claim):
            if not _is_known(value, known):
                if raw not in v.unknown_numbers:
                    v.unknown_numbers.append(raw)
            elif sources and not _is_known(value, operator) and not any(_is_known(value, turn.numbers_for(s)) for s in sources):
                refs = ", ".join(f"ev:{s[:8]}" for s in dict.fromkeys(sources))
                v.misattributed.append(f"{raw} w zdaniu „{_short(claim)}” nie pochodzi z {refs}")
    # Narzędzie zwróciło błąd, a odpowiedź i tak stwierdza fakt bez źródła: sekcja Źródła byłaby pusta (#224).
    v.uncited = bool(list(tool_errors)) and not (_refs(text) or turn.ids or _states_no_data(text))
    v.ok = not (v.unknown_numbers or v.unknown_refs or v.foreign_refs or v.misattributed or v.uncited)
    return v


def feedback_for(v: Validation) -> str:
    parts = []
    if v.unknown_numbers:
        parts.append(f"liczby {', '.join(v.unknown_numbers)} nie występują w wynikach narzędzi z tej tury")
    if v.unknown_refs:
        parts.append(f"zdarzenia {', '.join('ev:' + r for r in v.unknown_refs)} nie istnieją w bazie")
    if v.foreign_refs:
        parts.append(f"zdarzenia {', '.join('ev:' + r for r in v.foreign_refs)} nie pochodzą z wyników narzędzi z tej tury – cytuj tylko id zwrócone teraz")
    if v.misattributed:
        parts.append("; ".join(v.misattributed) + " – przy liczbie cytuj zdarzenie, z którego ona pochodzi")
    if v.uncited:
        parts.append("narzędzie zwróciło błąd, a odpowiedź nie cytuje żadnego źródła – nie podawaj faktów bez [ev:…], napisz „brak danych”")
    return (
        "Popraw odpowiedź: " + "; ".join(parts) + ". Używaj wyłącznie liczb z wyników narzędzi "
        "i cytuj źródła jako [ev:<pierwsze 8 znaków id>]. Nie licz niczego samodzielnie."
    )


def _age(ev: Event, now: datetime) -> str:
    minutes = max(0.0, (now - ev.ts).total_seconds() / 60)
    if minutes < 60:
        return f"{int(minutes)} min temu"
    hours = minutes / 60
    if hours < 48:
        h = round(hours, 1)
        return f"{int(h) if h.is_integer() else str(h).replace('.', ',')} h temu"
    return f"{int(hours // 24)} dni temu"


def sources_section(event_ids: Iterable[str], store, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    lines = []
    for eid in event_ids:
        ev = store.get(eid)
        if ev is not None:
            lines.append(f"- ev:{ev.id[:8]} → {ev.source.file}, {ev.source.locator}, {ev.node}, {_age(ev, now)}")
    return "Źródła:\n" + "\n".join(lines) if lines else "Źródła: brak"


@dataclass
class Answer:
    text: str
    verified: bool
    problems: list[str]
    cited_ids: list[str]


def finalize_answer(
    generate: Callable[[str | None], str],
    results: list[ToolResult],
    store,
    allowed: Iterable[float] = (),
    now: datetime | None = None,
    tool_errors: Iterable[str] = (),
) -> Answer:
    """`generate(None)` daje pierwszą odpowiedź, `generate(feedback)` poprawioną (jedna próba)."""
    allowed, tool_errors = list(allowed), list(tool_errors)
    text = generate(None)
    v = validate_answer(text, results, store, allowed, tool_errors)
    if not v.ok:
        text = generate(feedback_for(v))
        v = validate_answer(text, results, store, allowed, tool_errors)

    body = text.rstrip()
    if not v.ok:
        body += "\n\n⚠ niezweryfikowane: " + ", ".join(v.problems)

    cited = v.cited_ids
    if not cited:
        cited = list(dict.fromkeys(eid for r in results for eid in r.event_ids))
    return Answer(text=f"{body}\n\n{sources_section(cited, store, now)}", verified=v.ok, problems=v.problems, cited_ids=cited)
