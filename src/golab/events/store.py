"""Append-only SQLite store zdarzeń GołąbAI: fakty tylko dopisujemy, nigdy nie zmieniamy ani nie usuwamy."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from golab.schemas import Event, EventType, Source, event_id, make_event


class EventStore:
    def __init__(self, path: str | Path, node: str):
        self.node = node
        self.path = Path(path)
        # Świeży klon nie ma var/; bez tego pierwsze uruchomienie kończy się OperationalError.
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute("PRAGMA journal_mode=WAL")
        with self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, node TEXT NOT NULL, seq INTEGER NOT NULL, "
                "ts TEXT NOT NULL, type TEXT NOT NULL, subject TEXT NOT NULL, value_json TEXT NOT NULL, "
                "source_json TEXT NOT NULL, author TEXT NOT NULL, sig TEXT)"
            )
            self._db.execute("CREATE INDEX IF NOT EXISTS events_node_seq ON events(node, seq)")
            self._db.execute("CREATE INDEX IF NOT EXISTS events_type_subject ON events(type, subject)")

    def _insert(self, event: Event) -> int:
        cur = self._db.execute(
            "INSERT OR IGNORE INTO events VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                event.id,
                event.node,
                event.seq,
                event.ts.isoformat(),
                str(event.type),
                event.subject,
                json.dumps(event.value, ensure_ascii=False, sort_keys=True),
                event.source.model_dump_json(),
                event.author,
                event.sig,
            ),
        )
        return cur.rowcount

    def append(self, event: Event) -> bool:
        with self._db:
            return self._insert(event) == 1

    def new_event(self, type: EventType | str, subject: str, value: dict[str, Any], source: Source, author: str) -> Event:
        with self._db:
            # IMMEDIATE blokuje zapis od razu, więc dwa procesy na jednej bazie nie dostaną tego samego seq.
            self._db.execute("BEGIN IMMEDIATE")
            # Dedup przed przydzieleniem seq: ponowny import tego samego faktu nie zużywa numeru.
            existing = self.get(event_id(self.node, type, subject, value, source))
            if existing is not None:
                return existing
            seq = self._db.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM events WHERE node = ?", (self.node,)
            ).fetchone()[0] + 1
            event = make_event(self.node, seq, type, subject, value, source, author)
            self._insert(event)
        return event

    def all(self, type: EventType | str | None = None, subject: str | None = None, node: str | None = None) -> list[Event]:
        clauses, params = [], []
        for column, val in (("type", None if type is None else str(type)), ("subject", subject), ("node", node)):
            if val is not None:
                clauses.append(f"{column} = ?")
                params.append(val)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._db.execute(
            "SELECT id, node, seq, ts, type, subject, value_json, source_json, author, sig FROM events"
            f"{where} ORDER BY node, seq",
            params,
        ).fetchall()
        return [self._row_to_event(row) for row in rows]

    def get(self, event_id: str) -> Event | None:
        row = self._db.execute(
            "SELECT id, node, seq, ts, type, subject, value_json, source_json, author, sig FROM events WHERE id = ?",
            (event_id,),
        ).fetchone()
        return self._row_to_event(row) if row is not None else None

    def knowledge_vector(self) -> dict[str, int]:
        # Węzeł z brakującym seq=1 ma wektor 0: nie znamy jego ciągłej historii.
        vector: dict[str, int] = {}
        for node, seq in self._db.execute("SELECT node, seq FROM events ORDER BY node, seq"):
            if node not in vector:
                vector[node] = 0
            if seq == vector[node] + 1:
                vector[node] = seq
        return vector

    def backup_to(self, dest: str | Path) -> None:
        """Spójna kopia bazy (SQLite backup API, bezpieczne przy WAL i otwartych połączeniach)."""
        target = sqlite3.connect(dest)
        try:
            self._db.backup(target)
        finally:
            target.close()

    def close(self) -> None:
        self._db.close()

    @staticmethod
    def _row_to_event(row: tuple) -> Event:
        id_, node, seq, ts, type_, subject, value_json, source_json, author, sig = row
        return Event(
            id=id_,
            node=node,
            seq=seq,
            ts=datetime.fromisoformat(ts),
            type=EventType(type_),
            subject=subject,
            value=json.loads(value_json),
            source=Source.model_validate_json(source_json),
            author=author,
            sig=sig,
        )
