from __future__ import annotations

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="golab", description="GołąbAI – lokalni agenci odporni na kryzys")
    sub = parser.add_subparsers(dest="command", required=True)

    acp = sub.add_parser("acp", help="Serwer ACP po stdio dla JetBrains Air")
    acp.add_argument("--node", required=True, help='Węzeł, np. "gmina" albo "stacja-orlik"')
    acp.add_argument("--db", required=True, help="Ścieżka do bazy SQLite węzła, np. var/gmina.db")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "acp":
        print(f"golab acp --node {args.node} --db {args.db}: serwer ACP jeszcze nie istnieje (issue #5)", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
