import re
from datetime import UTC, datetime
from pathlib import Path

import golab.events
from golab.events.store import EventStore
from golab.schemas import Source, make_event

SRC = Source(file="data/stacja_orlik/stany.xlsx", locator="Stany!A2:C9")
VALUE = {"paliwo_on_litry": 8000.0, "dystrybutor_dziala": False}


def test_append_twice_stores_once(tmp_path):
    store = EventStore(tmp_path / "events.db", "stacja-orlik")
    event = make_event("stacja-orlik", 1, "status", "stan_stacji", VALUE, SRC, "kierownik")
    assert store.append(event) is True
    assert store.append(event) is False
    assert len(store.all()) == 1


def test_new_event_is_idempotent_and_does_not_consume_seq(tmp_path):
    store = EventStore(tmp_path / "events.db", "stacja-orlik")
    a = store.new_event("status", "stan_stacji", {"x": 1}, SRC, "k")
    b = store.new_event("status", "stan_stacji", {"x": 1}, SRC, "k")
    assert b.id == a.id
    assert b.seq == a.seq == 1
    c = store.new_event("status", "stan_stacji", {"x": 2}, SRC, "k")
    assert c.seq == 2
    assert len(store.all()) == 2


def test_new_event_seq_follows_existing_events_of_own_node(tmp_path):
    store = EventStore(tmp_path / "events.db", "stacja-orlik")
    store.append(make_event("gmina", 5, "status", "agregat", {"a": 1}, SRC, "operator"))
    store.append(make_event("stacja-orlik", 3, "status", "agregat", {"a": 2}, SRC, "operator"))
    event = store.new_event("status", "stan_stacji", {"x": 1}, SRC, "k")
    assert event.seq == 4


def test_knowledge_vector_stops_at_gap(tmp_path):
    store = EventStore(tmp_path / "events.db", "gmina")
    for seq in (1, 2, 4):
        store.append(make_event("gmina", seq, "status", "agregat", {"s": seq}, SRC, "operator"))
    store.append(make_event("stacja-orlik", 2, "status", "agregat", {"s": 2}, SRC, "operator"))
    assert store.knowledge_vector() == {"gmina": 2, "stacja-orlik": 0}


def test_import_order_does_not_change_all(tmp_path):
    events = [
        make_event("gmina", 2, "status", "agregat", {"s": 2}, SRC, "operator"),
        make_event("stacja-orlik", 1, "status", "stan_stacji", {"s": 1}, SRC, "kierownik"),
        make_event("gmina", 1, "need", "plan_paliwowy", {"s": 1}, SRC, "operator"),
        make_event("stacja-orlik", 3, "resource", "tankowanie", {"s": 3}, SRC, "kierownik"),
        make_event("stacja-orlik", 2, "status", "stan_stacji", {"s": 2}, SRC, "kierownik"),
    ]
    store_a = EventStore(tmp_path / "a.db", "gmina")
    store_b = EventStore(tmp_path / "b.db", "gmina")
    for event in events:
        store_a.append(event)
    for event in reversed(events):
        store_b.append(event)
    ids_a = [e.id for e in store_a.all()]
    assert ids_a == [e.id for e in store_b.all()]
    assert [(e.node, e.seq) for e in store_a.all()] == sorted((e.node, e.seq) for e in events)


def test_all_filters(tmp_path):
    store = EventStore(tmp_path / "events.db", "gmina")
    store.append(make_event("gmina", 1, "status", "agregat", {"s": 1}, SRC, "operator"))
    store.append(make_event("gmina", 2, "need", "agregat", {"s": 2}, SRC, "operator"))
    store.append(make_event("gmina", 3, "status", "plan_paliwowy", {"s": 3}, SRC, "operator"))
    store.append(make_event("stacja-orlik", 1, "status", "agregat", {"s": 4}, SRC, "kierownik"))
    assert {e.seq for e in store.all(type="status")} == {1, 3}
    assert {e.seq for e in store.all(subject="agregat")} == {1, 2}
    assert {(e.node, e.seq) for e in store.all(node="stacja-orlik")} == {("stacja-orlik", 1)}


def test_get_roundtrip(tmp_path):
    store = EventStore(tmp_path / "events.db", "stacja-orlik")
    event = store.new_event("status", "stan_stacji", VALUE, SRC, "kierownik")
    assert event.ts.tzinfo == UTC
    assert store.get(event.id) == event
    assert store.get("missing") is None


def test_persists_across_reopen(tmp_path):
    path = tmp_path / "events.db"
    store = EventStore(path, "stacja-orlik")
    event = store.new_event("status", "stan_stacji", VALUE, SRC, "kierownik")
    store.close()
    reopened = EventStore(path, "stacja-orlik")
    assert reopened.get(event.id) == event
    reopened.close()


def test_no_update_or_delete_in_events_code():
    events_dir = Path(golab.events.__file__).parent
    for path in events_dir.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\b(UPDATE|DELETE)\b", text), path


def test_creates_missing_db_directory(tmp_path):
    path = tmp_path / "nowy" / "katalog" / "g.db"
    EventStore(path, "gmina").close()
    assert path.is_file()


def test_wal_mode(tmp_path):
    store = EventStore(tmp_path / "events.db", "gmina")
    assert store._db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    store.close()
