import sqlite3

import pytest

from golab.audit.blackbox import BlackBox, audit_log
from golab.events.store import EventStore
from golab.schemas import ToolResult


@pytest.fixture
def db(tmp_path):
    return tmp_path / "gmina.db"


@pytest.fixture
def box(db):
    b = BlackBox(db, node="gmina")
    yield b
    b.close()


def _tool(**kwargs):
    return ToolResult(summary="ok", data=kwargs, event_ids=["a" * 64, "b" * 64])


def test_records_prompt_tool_call_permission_and_response_in_order(box):
    box.prompt("s1", "Co z paliwem?")
    result = box.call_tool("s1", "forecast_generators", _tool, {"x": 1})
    box.permission_request("s1", "Zatwierdzić plan PLAN-1?", {"plan_id": "PLAN-1"})
    box.permission_decision("s1", "Zatwierdzić plan PLAN-1?", "allow", operator="Anna")
    box.response("s1", "Plan gotowy.", verified=True)

    entries = box.recent(10)
    assert [e["kind"] for e in entries] == ["prompt", "tool_call", "permission_request", "permission_decision", "response"]
    call = entries[1]
    assert call["name"] == "forecast_generators"
    assert call["payload"]["args"] == {"x": 1}
    assert call["payload"]["event_ids"] == result.event_ids
    assert call["payload"]["duration_ms"] >= 0
    assert entries[3]["payload"] == {"decision": "allow", "operator": "Anna"}


def test_tool_error_is_recorded_and_reraised(box):
    def broken():
        raise ValueError("nieznany plan PLAN-x")

    with pytest.raises(ValueError):
        box.call_tool("s1", "approve_plan", broken, {})

    (entry,) = box.recent(1)
    assert entry["kind"] == "tool_call" and "nieznany plan PLAN-x" in entry["payload"]["error"]


def test_audit_lives_in_the_same_db_as_events_and_survives_reopen(db):
    store = EventStore(db, node="gmina")
    box = BlackBox(db, node="gmina")
    box.prompt("s1", "hej")
    box.close()
    store.close()

    reopened = BlackBox(db, node="gmina")
    assert [e["payload"]["text"] for e in reopened.recent(5)] == ["hej"]
    tables = {r[0] for r in sqlite3.connect(db).execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"events", "audit"} <= tables


def test_audit_is_append_only(box, db):
    box.prompt("s1", "hej")
    con = sqlite3.connect(db)
    with pytest.raises(sqlite3.DatabaseError, match="tylko dopisywanie"):
        con.execute("UPDATE audit SET name = 'x'")
    with pytest.raises(sqlite3.DatabaseError, match="tylko dopisywanie"):
        con.execute("DELETE FROM audit")


def test_recent_returns_last_n_oldest_first(box):
    for i in range(5):
        box.prompt("s1", f"p{i}")
    assert [e["payload"]["text"] for e in box.recent(2)] == ["p3", "p4"]


def test_audit_log_tool_summarizes_history(box):
    box.prompt("s1", "Co z paliwem?")
    box.call_tool("s1", "propose_fuel_plan", _tool, {"hours": 2})
    box.permission_decision("s1", "Zatwierdzić plan PLAN-1?", "allow", operator="Anna")
    box.record("s1", "sync", "import_bundle", {"channel": "usb", "events": 7})

    result = audit_log(box, n=20)

    assert isinstance(result, ToolResult)
    assert len(result.data["entries"]) == 4
    assert "propose_fuel_plan" in result.summary and "Anna" in result.summary and "allow" in result.summary
    assert "usb" in result.summary
    assert result.event_ids == ["a" * 64, "b" * 64]
