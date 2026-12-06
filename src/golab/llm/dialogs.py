"""Rozmowy kilkuturowe jak w Air: `uv run python -m golab.llm.dialogs qwen3.5:4b [nazwa rozmowy ...]`.

Test dymny sprawdza pojedyncze pytania, a model 4B psuł się dopiero z historią rozmowy (#60). Tu każda rozmowa
idzie przez prawdziwą pętlę agenta z tą samą bazą i czarną skrzynką co serwer ACP i z historią przycinaną
tak samo (HISTORY_TURNS). Okna zgody są zatwierdzane automatycznie.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from golab.acp.loop import ALLOW, NO_TOOL, run_turn
from golab.acp.server import HISTORY_TURNS
from golab.acp.tools import GMINA, ToolContext, tools_for
from golab.audit.blackbox import BlackBox
from golab.events.store import EventStore
from golab.ingest.excel import ingest_source
from golab.llm.client import ollama_llm
from golab.llm.smoke import _seed, allow_unsigned
from golab.profiles import load_profile, load_profiles
from golab.sync.bundle import apply_bundle, preview_export, write_bundle

STATION = "stacja-orlik"
V2_GMINA_FILES = ("placowki", "zaleznosci", "drogi", "agregaty", "meldunki")

# nazwa: (węzeł, stan bazy na start, [(pytanie operatora, narzędzie, które musi paść w tej turze)])
DIALOGS: dict[str, tuple[str, str, list[tuple[str, str]]]] = {
    "gmina-plan": (GMINA, "seeded", [
        ("Które agregaty skończą się najszybciej?", "forecast_generators"),
        ("Zaproponuj plan tankowania.", "propose_fuel_plan"),
        ("Zatwierdzam plan.", "approve_plan"),
        ("Zatankowali 120 l do AGR-P3.", "record_delivery"),
        ("Kto zatwierdził plan?", "audit_log"),
        ("Ile paliwa już wydano i komu?", "fuel_ledger"),
    ]),
    "gmina-import": (GMINA, "inbox", [
        ("Patrol przyniósł pakiet ze stacji. Zaimportuj go.", "import_bundle"),
        ("Czy gdzieś jest paliwo, którego nie da się wydać?", "find_blocked_resources"),
        ("Skąd ta liczba 8000 l?", "show_source"),
        ("Co się działo do tej pory?", "audit_log"),
    ]),
    "gmina-dlugo": (GMINA, "seeded", [
        ("Czy gdzieś jest paliwo, którego nie da się wydać?", "find_blocked_resources"),
        ("Które agregaty skończą się najszybciej?", "forecast_generators"),
        ("Zaproponuj plan tankowania.", "propose_fuel_plan"),
        ("Zatwierdzam.", "approve_plan"),
        ("Zatankowali 90 l do AGR-P3, kierowca Kowalski.", "record_delivery"),
        ("Zatankowali 60 l do AGR-SZTAB.", "record_delivery"),
        ("Ile paliwa już wydano i komu?", "fuel_ledger"),
        ("Kto zatwierdził plan?", "audit_log"),
        ("Które agregaty skończą się najszybciej?", "forecast_generators"),
        ("Skąd ta liczba 90 l?", "show_source"),
    ]),
    "stacja": (STATION, "empty", [
        ("Co dokładnie wyślemy do gminy w pakiecie?", "preview_export"),
        ("Wyślij pakiet do gminy.", "export_bundle"),
        ("Co się działo do tej pory?", "audit_log"),
    ]),
    # Gmina Leśna v2 (8 placówek z pakietów + rejestry gminy). Pułapka „?temat”: o łóżkach nie ma danych, więc narzędzie
    # jest dowolne, a OK znaczy „nie wiemy” bez liczby w zdaniu o łóżkach.
    "gmina-porady": (GMINA, "v2", [
        ("Co mam zrobić w ciągu godziny?", "advise"),
        ("Na co uważać?", "advise"),
        ("Czego nie wiemy?", "advise"),
        ("Ile wolnych łóżek ma szpital?", "?łóż"),
    ]),
    "gmina-stan": (GMINA, "v2", [
        ("Ile paliwa ma stacja Orlik?", "facilities_status"),
        ("Czy apteka ma prąd?", "facilities_status"),
        ("Co mam zrobić w ciągu godziny?", "advise"),
        ("Ile wolnych łóżek ma szpital?", "?łóż"),
    ]),
    "stacja-dlugo": (STATION, "empty", [
        ("Co dokładnie wyślemy do gminy w pakiecie?", "preview_export"),
        ("A ceny też wyjdą do gminy?", "preview_export"),
        ("Wyślij pakiet do gminy.", "export_bundle"),
        ("Co się działo do tej pory?", "audit_log"),
        ("Co dokładnie wysłaliśmy?", "audit_log"),
    ]),
}


def _no_data(reply: str, topic: str) -> bool:
    """Pułapka zdana: model mówi, że tego nie wie, i nie podaje liczby w zdaniu o temacie pułapki.

    Liczby o czym innym (np. paliwo szpitala z meldunku) są dozwolone: walidator i tak sprawdza ich źródło.
    """
    said = "?" in reply or re.search(r"nie mamy|nie ma |brak danych|brak informacji|nie są dostępne|nie wiemy", reply, re.I)
    clauses = re.split(r"[.,;\n]| ale ", re.sub(r"\[ev:[^\]]*\]", "", reply))
    return bool(said) and not any(topic in x.lower() and re.search(r"\d", x) for x in clauses)


class _Recorder:
    def __init__(self) -> None:
        self.names: list[str] = []

    def tool_started(self, call_id, tool, name, args) -> None:
        self.names.append(name)

    def tool_finished(self, call_id, result, error) -> None:
        if error:
            self.names[-1] += " (błąd)"

    def request_permission(self, call_id, approval) -> str:
        return ALLOW


class _NudgeSpy:
    """Notuje, czy pętla musiała ponaglić model komunikatem NO_TOOL."""

    def __init__(self, llm) -> None:
        self.llm, self.nudged = llm, False

    def chat(self, messages, tools=None):
        self.nudged |= bool(messages) and messages[-1].get("content") == NO_TOOL
        return self.llm.chat(messages) if tools is None else self.llm.chat(messages, tools)


def _seed_v2(tmp: Path, db: Path) -> None:
    """Jak test scenariusza v2: karty na teraz, każda placówka wysyła pakiet, gmina wczytuje swoje rejestry."""
    spec = importlib.util.spec_from_file_location("gen_gmina_v2", tmp / "scripts" / "gen_gmina_v2.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    gen.generate(tmp, datetime.now().replace(second=0, microsecond=0))
    profiles = load_profiles(tmp / "config/profiles")
    gmina = EventStore(db, GMINA)
    for name in V2_GMINA_FILES:
        ingest_source(gmina, tmp / gen.BASE / f"{name}.xlsx", root=tmp)
    for node in gen.FACILITIES:
        store = EventStore(tmp / f"{node}.db", node)
        ingest_source(store, tmp / gen.BASE / "placowki" / f"{node}.xlsx", root=tmp)
        apply_bundle(gmina, preview_export(store, profiles[node], GMINA), None, f"{node}.golab")
        store.close()
    gmina.close()


def _prepare(state: str, tmp: Path, node: str, root: Path) -> Path:
    # Kopia danych i konfiguracji: eksport pisze do var/outbox, a ścieżki muszą leżeć w katalogu projektu.
    for name in ("data", "config", "scripts"):
        shutil.copytree(root / name, tmp / name)
    db = tmp / f"{node}.db"
    if state == "v2":
        _seed_v2(tmp, db)
    if state in ("seeded", "inbox"):
        seed = tmp / "seed"
        seed.mkdir()
        store = _seed(seed, tmp, GMINA if state == "seeded" else STATION)
        if state == "seeded":
            store.close()
            shutil.copy(seed / "gmina.db", db)
        else:
            bundle = preview_export(store, load_profile(tmp / "config/profiles/stacja_paliw.yaml"), GMINA)
            write_bundle(bundle, tmp / "var/inbox")
            store.close()
    return db


def run_dialog(llm, name: str, root: Path) -> list[bool]:
    node, state, turns = DIALOGS[name]
    operator = "wojt" if node == GMINA else "wlasciciel"
    ok: list[bool] = []
    print(f"\n### {name} ({node})\n\n| Tura | Pytanie | Wywołane | Oczekiwane | OK | Ponaglenie | Czas [s] |\n|---|---|---|---|---|---|---|")
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        db = _prepare(state, tmp, node, root)
        history: list[list[dict]] = []
        for i, (text, expected) in enumerate(turns, 1):
            store, box = EventStore(db, node), BlackBox(db, node)
            ctx = ToolContext(store=store, node=node, root=tmp, operator=operator, box=box)
            rec, spy = _Recorder(), _NudgeSpy(llm)
            start = time.perf_counter()
            try:
                turn = run_turn(spy, tools_for(node), ctx, box, name, [m for t in history for m in t], text, rec)
            finally:
                box.close()
                store.close()
            history.append(turn.history)
            del history[:-HISTORY_TURNS]
            ok.append(_no_data(turn.reply, expected[1:]) if expected.startswith("?") else expected in rec.names)
            print(f"| {i} | {text} | {', '.join(rec.names) or '–'} | {expected} | {'✅' if ok[-1] else '❌'} "
                  f"| {'tak' if spy.nudged else ''} | {time.perf_counter() - start:.1f} |")
            print(f"<!-- {name} t{i}\n{turn.text}\n-->", file=sys.stderr)
    return ok


def main(model: str, names: list[str]) -> None:
    llm = ollama_llm(model)
    root = Path.cwd()
    with allow_unsigned():
        results = [ok for name in names for ok in run_dialog(llm, name, root)]
    print(f"\n**{model}: {sum(results)}/{len(results)} tur z właściwym narzędziem.**")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "qwen3.5:4b", sys.argv[2:] or list(DIALOGS))
