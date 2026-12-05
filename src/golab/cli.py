from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="golab", description="GołąbAI – lokalni agenci odporni na kryzys")
    sub = parser.add_subparsers(dest="command", required=True)

    acp = sub.add_parser("acp", help="Serwer ACP po stdio dla JetBrains Air")
    acp.add_argument("--node", required=True, help='Węzeł, np. "gmina" albo "stacja-orlik"')
    acp.add_argument("--db", required=True, help="Ścieżka do bazy SQLite węzła, np. var/gmina.db")
    acp.add_argument("--operator", help='Kto zatwierdza w oknach zgody, np. "wójt"; domyślnie GOLAB_OPERATOR albo "operator"')
    acp.add_argument("--keys-dir", type=Path, help="Katalog kluczy węzła; względna ścieżka liczy się od katalogu projektu. Domyślnie var/keys")
    acp.add_argument(
        "--source", help="Excel węzła dla ingest_source bez ścieżki, względem katalogu projektu, np. var/laptop_a/karta/apteka-lipowa.xlsx"
    )
    sub.add_parser("doctor", help="Sprawdź instalację: Python, var/, profile, dane, klucze, Ollama i model")

    from golab.sync.cli import add_commands

    add_commands(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # stdout belongs to the ACP JSON-RPC stream; any stray print there breaks the client.
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if args.command == "acp":
        from golab.acp.server import serve

        serve(args.node, Path(args.db), args.operator, args.keys_dir, args.source)
        return 0
    if args.command == "doctor":
        from golab.doctor import run_doctor

        return run_doctor()
    from golab.sync.cli import run

    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
