"""Placówka bez Air: ten sam agent co w ACP, w terminalu. Operator daje zgodę, pakiet ląduje na pendrive."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
import uuid
import webbrowser
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from golab.acp.bundles import OUTBOX_ENV, outbox_dir
from golab.acp.loop import run_turn
from golab.acp.plan import ALLOW, REJECT, tool_title
from golab.acp.tools import Approval, Tool, ToolContext, node_source, operator_name, tools_for
from golab.audit.blackbox import BlackBox
from golab.events.store import EventStore
from golab.ingest.card import profile_for
from golab.ingest.excel import source_file
from golab.llm.client import LLMUnavailable, llm_from_env
from golab.schemas import ToolResult

DOMYSLNE = "Przygotuj pakiet dla gminy i zapisz go na pendrive."
YES = ("t", "tak", "y", "yes")


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _decision(answer: str) -> str:
    return ALLOW if answer.strip().lower() in YES else REJECT


def _read(prompt: str) -> str:
    # Brak wejścia (EOF, np. potok bez odpowiedzi) to odmowa, jak Enter: domyślnie NIE.
    try:
        return input(prompt)
    except EOFError:
        return ""


def registry_name(root: Path, node: str) -> str | None:
    """Nazwa placówki z rejestru gminy w repo (#227), żeby nagłówek okna mówił to samo co dashboard i Bielik."""
    import openpyxl

    path = root / "data/gmina_v2/placowki.xlsx"
    if not path.exists():
        return None
    # Nagłówek jest kosmetyczny: błędny plik nie może zatrzymać wysłania pakietu.
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            rows = wb["Placowki"].iter_rows(values_only=True)
            head = list(next(rows))
            i_id, i_nazwa = head.index("id"), head.index("nazwa")
            for row in rows:
                if row[i_id] == node:
                    return str(row[i_nazwa] or "").strip() or None
            return None
        finally:
            wb.close()
    except (OSError, KeyError, ValueError, IndexError, StopIteration, zipfile.BadZipFile):
        return None


class _Terminal:
    """Emitter tury dla terminala: pokazuje kroki i pyta o zgodę. Z oknem zgoda może przyjść też z przeglądarki."""

    def __init__(self, ctx: ToolContext, okno: Any = None, src: str | None = None) -> None:
        self.ctx, self.okno, self.src = ctx, okno, src
        self.names: dict[str, str] = {}
        self.signed: dict[str, bool] = {}

    def send_events(self) -> None:
        if self.okno is not None:
            self.okno.events([(e.id, e.source.locator) for e in self.ctx.store.all(node=self.ctx.node) if e.source and e.source.file == self.src])

    def tool_started(self, call_id: str, tool: Tool | None, name: str, args: dict[str, Any]) -> None:
        self.names[call_id] = name
        print(f"{_now()}  ▶ {tool_title(name, args)}", flush=True)

    def tool_finished(self, call_id: str, result: ToolResult | None, error: str | None) -> None:
        name = self.names.pop(call_id, "")
        if error is not None:
            print(f"{_now()}  ✗ {error}", flush=True)
        elif result is not None:
            print(f"{_now()}  ✓ {(result.summary.splitlines() or [''])[0]}", flush=True)
            if name == "export_bundle":
                self._saved(call_id, result)
        self.send_events()

    def _saved(self, call_id: str, result: ToolResult) -> None:
        bundle_id = result.data.get("bundle_id")
        if result.data.get("decision") == "rejected" or not bundle_id:
            return
        path = outbox_dir(self.ctx) / f"{self.ctx.node}__gmina__{bundle_id[:8]}.golab"
        if not path.exists():
            return
        mark = "podpisany, zaszyfrowany" if self.signed.get(call_id) else "NIEPODPISANY"
        print(f"Zapisano na pendrive: {path} ({path.stat().st_size} B, {mark})", flush=True)
        if self.okno is not None:
            self.okno.saved(path)

    def request_permission(self, call_id: str, approval: Approval) -> str:
        self.signed[call_id] = bool(approval.details.get("signed"))
        print("\n" + "─" * 60)
        print(approval.title)
        print(approval.text)
        question = "Zgoda? [t/N]" + (" (albo kliknij w oknie)" if self.okno is not None else "") + " "
        decision = _decision(_read(question)) if self.okno is None else self._race(question, approval)
        print(f"Zgoda: {'TAK' if decision == ALLOW else 'NIE'}", flush=True)
        return decision

    def _race(self, question: str, approval: Approval) -> str:
        # Pierwsza odpowiedź wygrywa: terminal albo przeglądarka. Wątek czyta stdin, bo input() nie da się przerwać.
        d = self.okno.ask(approval)
        typed = threading.Event()

        def terminal() -> None:
            try:
                answer = input(question)
            except EOFError:
                return
            typed.set()  # przed set(): główny wątek po wyniku sprawdza, kto odpowiedział
            d.set(_decision(answer))

        threading.Thread(target=terminal, daemon=True).start()
        value = d.wait(0.2)
        while value is None:  # krótki timeout, żeby Ctrl+C działało w wątku głównym
            value = d.wait(0.2)
        if not typed.is_set():
            print("(odpowiedź z okna)")
        self.okno.decided(value)
        return value


def run(args: argparse.Namespace) -> int:
    # Walidacja przed modelem i przed zgodą: źle wpięty pendrive nie może zmarnować pytania do operatora.
    if args.outbox is not None and not Path(args.outbox).is_dir():
        print(f"golab placowka: nie ma katalogu {args.outbox}: wepnij pendrive albo popraw ścieżkę. Nic nie zapisano.", file=sys.stderr)
        return 2
    if args.outbox:
        os.environ[OUTBOX_ENV] = str(Path(args.outbox).resolve())

    root = Path.cwd().resolve()
    source_rel = None
    if args.source:
        source = (root / args.source).resolve()
        # Narzędzia czytają pliki tylko w katalogu projektu, więc karta spoza niego nie ma sensu.
        if not source.is_file() or not source.is_relative_to(root):
            print(f"golab placowka: karta {args.source} musi być plikiem w katalogu projektu {root}.", file=sys.stderr)
            return 2
        source_rel = source.relative_to(root).as_posix()

    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    store = EventStore(args.db, args.node)
    box = BlackBox(args.db, args.node)
    try:
        ctx = ToolContext(
            store=store, node=args.node, root=root, operator=args.operator or operator_name(), box=box,
            keys_dir=Path(args.keys_dir), source=source_rel,
        )
        return _session(args, ctx, box)
    finally:
        box.close()
        store.close()


def _session(args: argparse.Namespace, ctx: ToolContext, box: BlackBox) -> int:
    # Log httpx z każdym zapytaniem do Ollamy zaśmiecał ekran właściciela placówki.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    tools = tools_for(args.node)
    llm = llm_from_env()
    pytanie = args.pytanie or DOMYSLNE
    # Domyślne pytanie: wczytanie, eksport i okno zgody robi kod (okno zgody pokazuje pełny podgląd), model tylko streszcza.
    # Po wymuszonym preview_export qwen3.5:4b w 4 z 4 prób pisał „Zapisz pakiet?” w czacie zamiast wołać export_bundle.
    forced = ("export_bundle", {}) if pytanie == DOMYSLNE and "export_bundle" in tools else None
    session = "placowka-" + uuid.uuid4().hex[:8]

    okno, src, url = None, None, ""
    if args.okno:
        # W funkcji: moduł okna nie jest potrzebny bez --okno.
        from golab.sync.okno import Okno

        source_abs = ctx.root / node_source(ctx)
        okno = Okno(args.node, llm.model, source_abs, profile_for(args.node), args.nazwa or registry_name(ctx.root, args.node))
        url = okno.start(args.port)
        print(f"Okno: {url}", flush=True)
        webbrowser.open(url)
        src = source_file(source_abs, ctx.root)
    emitter = _Terminal(ctx, okno, src)

    print(f"GołąbAI – {args.node} · model {llm.model} · offline")
    print(f"Pakiety zapisane do: {outbox_dir(ctx)}")
    started = time.perf_counter()
    try:
        emitter.send_events()
        turn = run_turn(
            llm, tools, ctx, box, session, [], pytanie, emitter,
            on_plan=okno.plan if okno is not None else None, forced=forced,
        )
        seconds = time.perf_counter() - started
        print(turn.text)
        print(f"Czas tury: {seconds:.1f} s")
        if okno is None:
            return 0
        okno.finished(turn.text, seconds)
        print(f"Okno działa: {url}. Ctrl+C kończy.", flush=True)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            return 0
    except LLMUnavailable as exc:
        print(f"golab placowka: model niedostępny: {exc}. Sprawdź: golab doctor", file=sys.stderr)
        return 1
    finally:
        if okno is not None:
            okno.stop()
