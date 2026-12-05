"""Walidator cytatów: każda liczba w odpowiedzi musi pochodzić z wyników narzędzi tej tury,
a każde `[ev:<id8>]` musi istnieć w bazie. Przy błędzie jedna próba poprawy, potem dopisek „⚠ niezweryfikowane”.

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

    @property
    def problems(self) -> list[str]:
        return self.unknown_numbers + [f"ev:{r}" for r in self.unknown_refs]


def _resolve_refs(text: str, store) -> tuple[list[str], list[str]]:
    all_ids = [e.id for e in store.all()]
    cited, unknown = [], []
    refs = (part.strip() for m in _REF.finditer(text) for part in _REF_SEP.split(m.group(1)))
    for raw in refs:
        prefix = raw.lower()
        match = next((eid for eid in all_ids if eid.startswith(prefix)), None) if _HEX_ID.fullmatch(raw) else None
        if match is None:
            if raw not in unknown:
                unknown.append(raw)
        elif match not in cited:
            cited.append(match)
    return cited, unknown


def validate_answer(text: str, results: Iterable[ToolResult], store, allowed: Iterable[float] = ()) -> Validation:
    known = known_numbers(results) | {round(float(a), 6) for a in allowed}
    unknown_numbers = []
    for raw, value in _numbers_raw(text):
        if not _is_known(value, known) and raw not in unknown_numbers:
            unknown_numbers.append(raw)
    cited, unknown_refs = _resolve_refs(text, store)
    return Validation(ok=not unknown_numbers and not unknown_refs, unknown_numbers=unknown_numbers, unknown_refs=unknown_refs, cited_ids=cited)


def feedback_for(v: Validation) -> str:
    parts = []
    if v.unknown_numbers:
        parts.append(f"liczby {', '.join(v.unknown_numbers)} nie występują w wynikach narzędzi z tej tury")
    if v.unknown_refs:
        parts.append(f"zdarzenia {', '.join('ev:' + r for r in v.unknown_refs)} nie istnieją w bazie")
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
) -> Answer:
    """`generate(None)` daje pierwszą odpowiedź, `generate(feedback)` poprawioną (jedna próba)."""
    allowed = list(allowed)
    text = generate(None)
    v = validate_answer(text, results, store, allowed)
    if not v.ok:
        text = generate(feedback_for(v))
        v = validate_answer(text, results, store, allowed)

    body = text.rstrip()
    if not v.ok:
        body += "\n\n⚠ niezweryfikowane: " + ", ".join(v.problems)

    cited = v.cited_ids
    if not cited:
        cited = list(dict.fromkeys(eid for r in results for eid in r.event_ids))
    return Answer(text=f"{body}\n\n{sources_section(cited, store, now)}", verified=v.ok, problems=v.problems, cited_ids=cited)
