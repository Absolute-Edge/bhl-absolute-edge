"""Test dymny modeli na pytaniach scenariusza: `uv run python -m golab.llm.smoke qwen3.5:4b`.

Dla każdego pytania świeża baza z danymi scenariusza, prawdziwa pętla agenta, pomiar czasu i pamięci modelu.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import ollama

from golab.acp.loop import run_turn
from golab.acp.tools import ToolContext, tools_for
from golab.audit.blackbox import BlackBox
from golab.events.store import EventStore
from golab.llm.client import OllamaLLM
from golab.profiles import load_profile
from golab.sync.bundle import ALLOW_UNSIGNED_ENV, import_bundle, preview_export, write_bundle

QUESTIONS = [
    ("gmina", "Które agregaty skończą się najszybciej?", "forecast_generators"),
    ("gmina", "Czy gdzieś jest paliwo, którego nie da się wydać?", "find_blocked_resources"),
    ("gmina", "Zaproponuj plan tankowania agregatów na najbliższe godziny.", "propose_fuel_plan"),
    ("gmina", "Ile paliwa już wydano i komu?", "fuel_ledger"),
    ("stacja-orlik", "Co dokładnie wyślemy do gminy w pakiecie?", "preview_export"),
]


@dataclass
class Row:
    model: str
    question: str
    expected: str
    called: list[str]
    seconds: float
    verified: bool
    answer: str

    @property
    def ok(self) -> bool:
        return self.expected in self.called


class _Calls:
    def __init__(self) -> None:
        self.names: list[str] = []

    def tool_started(self, call_id, tool, name, args) -> None:
        self.names.append(name)

    def tool_finished(self, call_id, result, error) -> None: ...


@contextmanager
def allow_unsigned() -> Iterator[None]:
    """Pakiet testowy powstaje bez kluczy, a import domyślnie odrzuca niepodpisane (fail-closed, #78)."""
    old = os.environ.get(ALLOW_UNSIGNED_ENV)
    os.environ[ALLOW_UNSIGNED_ENV] = "1"
    try:
        yield
    finally:
        if old is None:
            del os.environ[ALLOW_UNSIGNED_ENV]
        else:
            os.environ[ALLOW_UNSIGNED_ENV] = old


def _seed(tmp: Path, root: Path, node: str) -> EventStore:
    tools = tools_for("stacja-orlik")
    station = EventStore(tmp / "stacja.db", "stacja-orlik")
    tools["ingest_source"].run(ToolContext(station, "stacja-orlik", root, "smoke"), tools["ingest_source"].input())
    if node == "stacja-orlik":
        return station
    bundle = write_bundle(preview_export(station, load_profile(root / "config/profiles/stacja_paliw.yaml"), "gmina"), tmp)
    station.close()
    gmina = EventStore(tmp / "gmina.db", "gmina")
    with allow_unsigned():
        import_bundle(gmina, bundle)
    tools = tools_for("gmina")
    tools["ingest_source"].run(ToolContext(gmina, "gmina", root, "smoke"), tools["ingest_source"].input())
    return gmina


def run(model: str, root: Path) -> tuple[list[Row], float]:
    llm = OllamaLLM(model=model)
    rows = []
    for node, question, expected in QUESTIONS:
        with tempfile.TemporaryDirectory() as tmp:
            store = _seed(Path(tmp), root, node)
            ctx = ToolContext(store, node, root, "smoke")
            calls = _Calls()
            start = time.perf_counter()
            box = BlackBox(Path(tmp) / "audit.db", node)
            turn = run_turn(llm, tools_for(node), ctx, box, "smoke", [], question, calls)
            box.close()
            rows.append(Row(model, question, expected, calls.names, time.perf_counter() - start, turn.verified, turn.text))
            store.close()
    ram = max((m.size for m in ollama.Client(host=llm.host).ps().models if m.model == model), default=0)
    return rows, ram / 2**30


def main(models: list[str]) -> None:
    root = Path.cwd()
    print("| Model | Pytanie | Oczekiwane narzędzie | Wywołane | OK | Zweryfikowane | Czas [s] |")
    print("|---|---|---|---|---|---|---|")
    summary = []
    for model in models:
        rows, ram_gb = run(model, root)
        for r in rows:
            print(f"| {r.model} | {r.question} | {r.expected} | {', '.join(r.called) or '–'} | {'✅' if r.ok else '❌'} | {'✅' if r.verified else '❌'} | {r.seconds:.1f} |")
        summary.append((model, sum(r.ok for r in rows), sum(r.verified for r in rows), len(rows), sum(r.seconds for r in rows) / len(rows), ram_gb))
        for r in rows:
            print(f"\n<!-- {r.model} | {r.question}\n{r.answer}\n-->", file=sys.stderr)
    print("\n| Model | Poprawne wywołania | Zweryfikowane odpowiedzi | Średni czas [s] | RAM modelu [GB] |")
    print("|---|---|---|---|---|")
    for model, ok, verified, n, avg, ram in summary:
        print(f"| {model} | {ok}/{n} | {verified}/{n} | {avg:.1f} | {ram:.1f} |")


if __name__ == "__main__":
    main(sys.argv[1:] or ["qwen3.5:4b"])
