"""Czarna skrzynka: dziennik promptów, wywołań narzędzi, próśb o zgodę, decyzji operatora i synchronizacji.

Osobna tabela `audit` w tej samej bazie co zdarzenia. Tylko dopisywanie – UPDATE i DELETE blokują triggery.

Wpięcie w pętlę agenta (#6/#14):
    box = BlackBox(db_path, node)
    box.prompt(session, text)
    result = box.call_tool(session, name, fn, args)       # woła fn(**args), zapisuje czas, event_ids albo błąd
    box.permission_request(session, title, details)
    box.permission_decision(session, title, decision, operator)
    box.response(session, text, verified, problems)
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from golab.schemas import ToolResult

KINDS = ("prompt", "tool_call", "permission_request", "permission_decision", "response", "sync")
_PREVIEW = 120


class BlackBox:
    def __init__(self, path: str | Path, node: str):
        self.node = node
        self._db = sqlite3.connect(path)
        self._db.execute("PRAGMA journal_mode=WAL")
        with self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, node TEXT NOT NULL, "
                "session TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, payload_json TEXT NOT NULL)"
            )
            for op in ("UPDATE", "DELETE"):
                self._db.execute(
                    f"CREATE TRIGGER IF NOT EXISTS audit_no_{op.lower()} BEFORE {op} ON audit "
                    "BEGIN SELECT RAISE(ABORT, 'audit: tylko dopisywanie'); END"
                )

    def record(self, session: str, kind: str, name: str, payload: dict[str, Any]) -> int:
        if kind not in KINDS:
            raise ValueError(f"nieznany rodzaj wpisu {kind!r}, dozwolone: {', '.join(KINDS)}")
        with self._db:
            cur = self._db.execute(
                "INSERT INTO audit(ts, node, session, kind, name, payload_json) VALUES (?,?,?,?,?,?)",
                (datetime.now(UTC).isoformat(), self.node, session, kind, name, json.dumps(payload, ensure_ascii=False, default=str)),
            )
        return cur.lastrowid

    def prompt(self, session: str, text: str) -> int:
        return self.record(session, "prompt", "user", {"text": text})

    def call_tool(self, session: str, name: str, fn: Callable[..., Any], args: dict[str, Any]) -> Any:
        """Woła narzędzie i zapisuje: nazwę, argumenty, event_ids wyniku, czas. Błąd też trafia do dziennika."""
        start = time.perf_counter()
        try:
            result = fn(**args)
        except Exception as e:
            self.record(session, "tool_call", name, {"args": args, "error": f"{type(e).__name__}: {e}", "duration_ms": _ms(start)})
            raise
        payload: dict[str, Any] = {"args": args, "duration_ms": _ms(start)}
        if isinstance(result, ToolResult):
            payload |= {"event_ids": result.event_ids, "summary": result.summary[:_PREVIEW]}
        elif (eid := getattr(result, "id", None)) is not None:
            payload["result_id"] = eid
        self.record(session, "tool_call", name, payload)
        return result

    def permission_request(self, session: str, title: str, details: dict[str, Any] | None = None) -> int:
        return self.record(session, "permission_request", title, {"details": details or {}})

    def permission_decision(self, session: str, title: str, decision: str, operator: str) -> int:
        return self.record(session, "permission_decision", title, {"decision": decision, "operator": operator})

    def response(self, session: str, text: str, verified: bool, problems: list[str] | None = None) -> int:
        return self.record(session, "response", "agent", {"text": text, "verified": verified, "problems": problems or []})

    def recent(self, n: int = 20) -> list[dict[str, Any]]:
        """Ostatnie n wpisów, od najstarszego."""
        rows = self._db.execute(
            "SELECT id, ts, node, session, kind, name, payload_json FROM audit ORDER BY id DESC LIMIT ?", (max(0, int(n)),)
        ).fetchall()
        return [
            {"id": r[0], "ts": r[1], "node": r[2], "session": r[3], "kind": r[4], "name": r[5], "payload": json.loads(r[6])}
            for r in reversed(rows)
        ]

    def close(self) -> None:
        self._db.close()


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


def _short(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= _PREVIEW else text[: _PREVIEW - 1] + "…"


def _describe(e: dict[str, Any]) -> str:
    p, kind = e["payload"], e["kind"]
    if kind == "prompt":
        what = f"operator: „{_short(p['text'])}”"
    elif kind == "tool_call":
        args = ", ".join(f"{k}={v!r}" for k, v in p.get("args", {}).items())
        tail = f"BŁĄD {p['error']}" if "error" in p else f"{len(p.get('event_ids', []))} zdarzeń"
        what = f"narzędzie {e['name']}({args}) → {tail}, {p.get('duration_ms', '?')} ms"
    elif kind == "permission_request":
        what = f"prośba o zgodę: {e['name']}"
    elif kind == "permission_decision":
        what = f"decyzja {p['operator']}: {p['decision']} – {e['name']}"
    elif kind == "response":
        what = "odpowiedź agenta" + ("" if p.get("verified") else " (⚠ niezweryfikowana)") + f": „{_short(p['text'])}”"
    else:
        what = f"{kind} {e['name']}: " + ", ".join(f"{k}={v}" for k, v in p.items())
    return f"{e['ts'][:19].replace('T', ' ')} [{e['session']}] {what}"


def audit_log(box: BlackBox, n: int = 20) -> ToolResult:
    """Narzędzie agenta: „co się działo?” – ostatnie n wpisów czarnej skrzynki."""
    entries = box.recent(n)
    if not entries:
        return ToolResult(summary="Czarna skrzynka jest pusta.", data={"entries": []}, event_ids=[])
    event_ids: list[str] = []
    for e in entries:
        for eid in e["payload"].get("event_ids", []):
            if eid not in event_ids:
                event_ids.append(eid)
    summary = f"Ostatnie {len(entries)} wpisów czarnej skrzynki ({box.node}):\n" + "\n".join(_describe(e) for e in entries)
    return ToolResult(summary=summary, data={"entries": entries}, event_ids=event_ids)
