"""Przykładowy „system apteki”: serwer MCP po stdio nad magazynem w SQLite (#249). Dane syntetyczne.

Udaje program magazynowy klienta, z którego agent placówki czyta stany przez MCP.
Uruchomienie: `python -m golab.ingest.system_apteki_mcp [ścieżka.db]`. Bazę z przykładowymi lekami
zakłada przy pierwszym uruchomieniu. Tylko odczyt.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

NAME = "system-apteki"
DEFAULT_DB = "var/system_apteki.db"
SEED = [  # nazwa, ilość, jm, wymaga chłodu, cena (zostaje w aptece)
    ("insulina", 140, "op.", True, 52.5),
    ("szczepionki", 35, "szt.", True, 89.0),
    ("paracetamol", 600, "op.", False, 6.2),
    ("sól fizjologiczna", 220, "szt.", False, 3.4),
]
TOOL = {
    "name": "stan_magazynu",
    "description": "Stan magazynu apteki z systemu apteki: ilość leku, jednostka, czy wymaga chłodu, cena. "
                   "Bez nazwy zwraca wszystkie leki.",
    "inputSchema": {"type": "object", "properties": {"nazwa": {"type": "string", "description": "np. insulina"}}},
}


def _db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS leki (nazwa TEXT PRIMARY KEY, ilosc INTEGER, jm TEXT, "
                   "wymaga_chlodu INTEGER, cena_zl REAL)")
        db.executemany("INSERT OR IGNORE INTO leki VALUES (?, ?, ?, ?, ?)", SEED)
    return db


def stan_magazynu(db: sqlite3.Connection, nazwa: str | None = None) -> dict[str, Any]:
    sql, args = "SELECT nazwa, ilosc, jm, wymaga_chlodu, cena_zl FROM leki", ()
    if nazwa:
        sql, args = sql + " WHERE lower(nazwa) = lower(?)", (nazwa.strip(),)
    leki = [{"nazwa": n, "ilosc": i, "jm": jm, "wymaga_chlodu": bool(c), "cena_zl": cena}
            for n, i, jm, c, cena in db.execute(sql + " ORDER BY nazwa", args)]
    text = "; ".join(f"{x['nazwa']}: {x['ilosc']} {x['jm']}" + (" (wymaga chłodu)" if x["wymaga_chlodu"] else "")
                     for x in leki) or f"brak leku „{nazwa}” w systemie apteki"
    return {"content": [{"type": "text", "text": text}], "structuredContent": {"leki": leki}}


def handle(db: sqlite3.Connection, msg: dict[str, Any]) -> dict[str, Any] | None:
    method, params = msg.get("method"), msg.get("params") or {}
    if "id" not in msg:
        return None  # powiadomienie, np. notifications/initialized
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                  "serverInfo": {"name": NAME, "version": "0.1"}}
    elif method == "tools/list":
        result = {"tools": [TOOL]}
    elif method == "tools/call" and params.get("name") == TOOL["name"]:
        result = stan_magazynu(db, (params.get("arguments") or {}).get("nazwa"))
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": f"nieznane narzędzie {params.get('name')}"}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": f"nieznana metoda {method}"}}
    return {"jsonrpc": "2.0", "id": msg["id"], "result": result}


def main(argv: list[str]) -> None:
    db = _db(Path(argv[0] if argv else DEFAULT_DB))
    for line in sys.stdin:
        if line.strip() and (reply := handle(db, json.loads(line))) is not None:
            print(json.dumps(reply, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
