"""Komendy bez LLM: klucze, pakiety .golab i ewidencja działają z terminala, nawet gdy model nie wstaje."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from golab.events.backup import backup, backup_dir, restore
from golab.events.ledger import fuel_ledger
from golab.events.store import EventStore
from golab.ingest.excel import ingest_source
from golab.planning.fuel import blocked_resources_report, forecast_generators
from golab.planning.plan import fuel_plan_report
from golab.profiles import load_profile
from golab.sync.bundle import (
    ALLOW_UNSIGNED_ENV,
    BundleError,
    import_bundle,
    offer_kept,
    preview_export,
    unsigned_allowed,
    write_bundle,
)
from golab.sync.crypto import KEYS_DIR, NodeKeys, generate_keys, load_keys, load_public, load_trusted, trust

__all__ = ["COMMANDS", "add_commands", "run"]

FUEL_COMMANDS = ("ingest", "blocked", "forecast", "plan", "approve", "deliver")
COMMANDS = ("keys", "trust", "export", "import", "ledger", "backup", "restore", "status", "serve", "placowka", *FUEL_COMMANDS)


def add_commands(sub: argparse._SubParsersAction) -> None:
    keys = sub.add_parser("keys", help="Wygeneruj klucze węzła (podpis i szyfrowanie pakietów)")
    keys.add_argument("--node", required=True)
    keys.add_argument("--keys-dir", default=KEYS_DIR)

    tr = sub.add_parser("trust", help="Dopisz klucz publiczny innego węzła do rejestru zaufanych")
    tr.add_argument("--node", required=True, help="Węzeł, którego klucz dodajemy")
    tr.add_argument("--pub", required=True, help="Plik .pub tego węzła")
    tr.add_argument("--keys-dir", default=KEYS_DIR)

    ex = sub.add_parser("export", help="Pokaż pakiet, zapytaj o zgodę i zapisz go do var/outbox")
    ex.add_argument("--db", required=True)
    ex.add_argument("--profile", required=True, help="Profil węzła, np. config/profiles/stacja_paliw.yaml")
    ex.add_argument("--to", required=True, help="Węzeł odbiorcy, np. gmina")
    ex.add_argument("--out", default="var/outbox")
    ex.add_argument("--keys-dir", default=KEYS_DIR)
    ex.add_argument("--yes", action="store_true", help="Bez pytania o zgodę (tylko skrypty i testy)")

    im = sub.add_parser("import", help="Wczytaj pakiety .golab do dziennika węzła")
    im.add_argument("--db", required=True)
    im.add_argument("--node", required=True)
    im.add_argument("files", nargs="+")
    im.add_argument("--keys-dir", default=KEYS_DIR)

    le = sub.add_parser("ledger", help="Ewidencja wydań paliwa")
    le.add_argument("--db", required=True)
    le.add_argument("--node", required=True)

    bk = sub.add_parser("backup", help="Kopia zapasowa bazy węzła (domyślnie GOLAB_BACKUP_DIR albo var/backup)")
    bk.add_argument("--db", required=True)
    bk.add_argument("--node", required=True)
    bk.add_argument("--to", help="Katalog kopii, np. pendrive")

    rs = sub.add_parser("restore", help="Przywróć bazę węzła z kopii zapasowej")
    rs.add_argument("--db", required=True)
    rs.add_argument("--node", required=True)
    rs.add_argument("--from", dest="source", required=True, help="Plik kopii .db")
    rs.add_argument("--force", action="store_true", help="Nadpisz istniejącą bazę (najpierw zostanie skopiowana)")

    ing = sub.add_parser("ingest", help="Wczytaj Excel (albo zdjęcie) węzła do dziennika")
    ing.add_argument("file")
    _node_db(ing)

    bl = sub.add_parser("blocked", help="Zablokowane zasoby: paliwo jest, prądu nie ma")
    _node_db(bl)

    fc = sub.add_parser("forecast", help="Agregaty krytyczne według czasu do wyczerpania paliwa")
    _node_db(fc)

    pl = sub.add_parser("plan", help="Policz plan zasilania i tankowania (bez zatwierdzenia)")
    _node_db(pl)
    pl.add_argument("--hours", type=float, default=2.0, help="Na ile godzin zasilić dystrybutor stacji")

    ap = sub.add_parser("approve", help="Zatwierdź plan paliwowy (pyta o zgodę)")
    _node_db(ap)
    ap.add_argument("--operator", required=True, help='Kto zatwierdza, np. "wójt"')
    ap.add_argument("--plan-id", dest="plan_id", help="Id planu; domyślnie ostatni proponowany")
    ap.add_argument("--yes", action="store_true", help="Bez pytania o zgodę (tylko skrypty i testy)")

    dl = sub.add_parser("deliver", help="Zapisz tankowanie agregatu według zatwierdzonego planu")
    _node_db(dl)
    dl.add_argument("--generator", required=True, help="Id agregatu, np. AGR-P3")
    dl.add_argument("--liters", type=float, required=True, help="Zatankowane litry")
    dl.add_argument("--operator", required=True, help="Na czyje polecenie")
    dl.add_argument("--kierowca", help="Kto fizycznie tankował")
    dl.add_argument("--plan-id", dest="plan_id", help="Id zatwierdzonego planu; domyślnie ostatni zatwierdzony")
    dl.add_argument("--yes", action="store_true", help="Bez pytania o zgodę (tylko skrypty i testy)")

    st = sub.add_parser("status", help="Ekran TERAZ: kolejka, czasy, plan i wydania w terenie (bez LLM)")
    _node_db(st)
    st.add_argument("--json", action="store_true", help="Wypisz snapshot jako JSON")

    sv = sub.add_parser("serve", help="Lokalne API dla dashboardu na 127.0.0.1 (snapshot, import, pytanie do AI)")
    _node_db(sv)
    sv.add_argument("--port", type=int, default=8765)
    sv.add_argument("--keys-dir", default=KEYS_DIR)

    pc = sub.add_parser("placowka", help="Placówka bez Air: agent wczytuje kartę, pokazuje pakiet, pyta o zgodę i zapisuje go na pendrive")
    pc.add_argument("--node", required=True)
    pc.add_argument("--db", required=True)
    pc.add_argument("--keys-dir", default=KEYS_DIR)
    pc.add_argument("--source", help="Karta placówki (Excel) względem katalogu projektu; bez tego węzeł bierze swój domyślny plik")
    pc.add_argument("--outbox", help="Katalog na pendrive; bez tego var/outbox")
    pc.add_argument("--pytanie", help='Pytanie do agenta; domyślnie "Przygotuj pakiet dla gminy i zapisz go na pendrive."')
    pc.add_argument("--operator", help='Kto zatwierdza, np. "kierowniczka"; domyślnie GOLAB_OPERATOR albo "operator"')
    pc.add_argument("--okno", action="store_true", help="Pokaż przebieg w przeglądarce (127.0.0.1)")
    pc.add_argument("--port", type=int, default=0, help="Port okna; 0 to dowolny wolny")
    pc.add_argument("--nazwa", help='Nazwa placówki w nagłówku okna; domyślnie z rejestru gminy (data/gmina_v2/placowki.xlsx), inaczej z --node')


def _node_db(p: argparse.ArgumentParser) -> None:
    p.add_argument("--db", required=True)
    p.add_argument("--node", required=True)


def _node_keys(node: str, keys_dir: str) -> NodeKeys | None:
    d = Path(keys_dir)
    if (d / f"{node}.key").exists():
        return load_keys(node, d)
    # Rejestr zaufanych bez własnego klucza to zgubiony klucz, a nie świadomy tryb bez podpisu.
    if (d / "trusted.json").exists():
        raise BundleError(
            f"Jest {d}/trusted.json, ale brak klucza węzła {d}/{node}.key. Przywróć klucz z kopii "
            f"albo wygeneruj nowy: golab keys --node {node} (i golab trust u pozostałych węzłów)"
        )
    if not unsigned_allowed():
        raise BundleError(
            f"Węzeł {node} nie ma kluczy w {d}/, a pakiety bez podpisu są wyłączone. Wygeneruj klucze: "
            f"golab keys --node {node}, potem golab trust --node <inny węzeł> --pub <jego plik .pub>. "
            f"Tylko testy i szybkie demo: {ALLOW_UNSIGNED_ENV}=1"
        )
    return None


def _export(args: argparse.Namespace) -> int:
    profile = load_profile(args.profile)
    store = EventStore(args.db, profile.node)
    try:
        bundle = preview_export(store, profile, args.to)
        kept = offer_kept(store, bundle)  # przed close: po nim store jest zamknięty
    finally:
        store.close()
    if not bundle.events:
        print("Nie ma zdarzeń do wysłania.")
        return 0

    keys = _node_keys(profile.node, args.keys_dir)
    recipient = None
    if keys is not None:
        recipient = load_trusted(Path(args.keys_dir) / "trusted.json").get(args.to)
        if recipient is None:
            raise BundleError(f"Brak klucza węzła {args.to} w rejestrze zaufanych: golab trust --node {args.to} --pub ...")

    print(f"Pakiet {profile.node} → {args.to}: {len(bundle.events)} zdarzeń")
    for e in bundle.events:
        fields = ", ".join(f"{k}={v}" for k, v in e.value.items() if k != "_pochodzi_z")
        print(f"  {e.subject}: {fields}  [źródło: {e.source.file} {e.source.locator}]")
    if kept:
        print("Zostaje w placówce (nie wychodzi):")
        for line in kept:
            print(f"  {line}")
    print("Podpisany i zaszyfrowany." if keys else f"NIEPODPISANY i niezaszyfrowany (tryb bez podpisu: {ALLOW_UNSIGNED_ENV}=1).")
    if not args.yes:
        try:
            answer = input("Wysłać? [t/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("t", "tak", "y", "yes"):
            print("Anulowano, nic nie zapisano.")
            return 1
    path = write_bundle(bundle, args.out, keys=keys, recipient=recipient)
    print(f"Zapisano {path} ({path.stat().st_size} B)")
    return 0


def _import(args: argparse.Namespace) -> int:
    keys = _node_keys(args.node, args.keys_dir)
    trusted = load_trusted(Path(args.keys_dir) / "trusted.json")
    store = EventStore(args.db, args.node)
    failed = 0
    try:
        # Każdy plik osobno: jeden zły plik z pendrive'a nie blokuje pozostałych.
        for f in args.files:
            try:
                r = import_bundle(store, f, keys=keys, trusted=trusted)
            except (BundleError, OSError) as exc:
                failed += 1
                print(f"{f}: odrzucony: {exc}", file=sys.stderr)
            else:
                # Bez kluczy import_bundle przyjmuje tylko niepodpisane, z kluczami tylko podpisane.
                mark = "NIEPODPISANY, " if keys is None else ""
                print(f"{f}: {mark}dodane {r.added}, duplikaty {r.duplicates}")
    finally:
        store.close()
    return 1 if failed else 0


def _gmina_tool(args: argparse.Namespace, store: EventStore, name: str, payload: dict):
    # Ta sama logika co w narzędziach ACP (ostatni plan, backup, odrzucenie), bez duplikowania.
    from golab.acp.tools import GMINA, ToolContext, ToolError, tools_for  # w funkcji: acp.tools importuje ten moduł

    tool = tools_for(GMINA)[name]
    ctx = ToolContext(store=store, node=args.node, root=Path.cwd(), operator=args.operator)
    try:
        return tool.run(ctx, tool.input(**payload))
    except ToolError as exc:
        # ValueError trafia do obsługi w run, która wypisuje ją czytelnie na stderr.
        raise ValueError(str(exc)) from exc


def _fuel(args: argparse.Namespace, store: EventStore) -> int:
    if args.command == "ingest":
        print(ingest_source(store, args.file).summary)
    elif args.command == "blocked":
        print(blocked_resources_report(store).summary)
    elif args.command == "forecast":
        print(forecast_generators(store).summary)
    elif args.command == "plan":
        print(fuel_plan_report(store, args.hours).summary)
    elif args.command == "approve":
        return _confirm(_gmina_tool(args, store, "approve_plan", {"plan_id": args.plan_id}), args.yes, "Zatwierdzić?")
    else:
        approval = _gmina_tool(args, store, "record_delivery", {
            "plan_id": args.plan_id, "generator_id": args.generator, "liters": args.liters, "kierowca": args.kierowca,
        })
        return _confirm(approval, args.yes, "Zapisać tankowanie?")
    return 0


def _status(args: argparse.Namespace, store: EventStore) -> int:
    from golab.events.wydania import in_field  # w funkcji: moduł ewidencji v2
    from golab.sync.status import load_expected, load_snapshot, render_status

    now = datetime.now().astimezone()
    snapshot = load_snapshot(store, now)
    if args.json:
        print(json.dumps(snapshot, ensure_ascii=False, indent=2))
    else:
        print(render_status(snapshot, in_field(store), load_expected(store, now)))
    return 0


def _confirm(approval, yes: bool, question: str) -> int:
    print(approval.title)
    print(approval.text)
    if not yes:
        try:
            answer = input(f"{question} [t/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("t", "tak", "y", "yes"):
            print(approval.on_reject().summary)
            return 1
    print(approval.on_allow().summary)
    return 0


def run(args: argparse.Namespace) -> int:
    try:
        if args.command == "keys":
            keys = generate_keys(args.node, args.keys_dir)
            print(f"Klucze węzła {keys.node}: {args.keys_dir}/{keys.node}.key (tajny), {args.keys_dir}/{keys.node}.pub")
            return 0
        if args.command == "trust":
            trust(args.node, load_public(args.pub), Path(args.keys_dir) / "trusted.json")
            print(f"Węzeł {args.node} dodany do zaufanych")
            return 0
        if args.command == "export":
            return _export(args)
        if args.command == "import":
            return _import(args)
        if args.command == "placowka":
            # W funkcji: placowka importuje acp.loop, a ten moduł nie jest potrzebny dla pozostałych komend.
            from golab.sync.placowka import run as placowka

            return placowka(args)
        if args.command == "serve":
            # W funkcji: api importuje ten moduł (cykl importów), a serwer nie potrzebuje store na poziomie run.
            from golab.sync.api import serve

            return serve(args)
        if args.command == "restore":
            saved = restore(args.source, args.db, args.node, force=args.force)
            if saved:
                print(f"Poprzednia baza zachowana w {saved}")
            print(f"Przywrócono {args.db} z {args.source}")
            return 0
        store = EventStore(args.db, args.node)
        try:
            if args.command == "backup":
                print(f"Kopia: {backup(store, 'reczna', args.to or backup_dir(store))}")
            elif args.command == "status":
                return _status(args, store)
            elif args.command in FUEL_COMMANDS:
                return _fuel(args, store)
            else:
                print(fuel_ledger(store).summary)
        finally:
            store.close()
        return 0
    except (BundleError, OSError, ValueError, sqlite3.Error) as exc:
        print(f"golab {args.command}: {exc}", file=sys.stderr)
        return 1
