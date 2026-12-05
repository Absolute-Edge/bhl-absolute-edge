import json
import threading
from pathlib import Path

import pytest

from golab.acp.loop import MAX_STEPS, PERMISSION_PENDING, run_turn
from golab.acp.stubs import NullBlackBox
from golab.acp.tools import ToolContext, tools_for
from golab.events.store import EventStore
from golab.llm.client import Reply, ScriptedLLM, ToolCall

REPO = Path(__file__).resolve().parents[2]


class Recorder:
    def __init__(self) -> None:
        self.started: list[str] = []
        self.finished: list[tuple[str, str | None]] = []

    def tool_started(self, call_id, tool, name, args):
        self.started.append(name)

    def tool_finished(self, call_id, result, error):
        self.finished.append((call_id, error))


@pytest.fixture
def ctx(tmp_path):
    store = EventStore(tmp_path / "gmina.db", "gmina")
    yield ToolContext(store=store, node="gmina", root=REPO, operator="wojt")
    store.close()


def _turn(llm, ctx, text="?", cancelled=None):
    rec = Recorder()
    result = run_turn(llm, tools_for(ctx.node), ctx, NullBlackBox(None, ctx.node), "s1", [], text, rec, cancelled)
    return result, rec


def _call(name, **args):
    return Reply("", [ToolCall(name, args)])


def test_tool_results_go_back_to_llm_with_short_event_ids(ctx):
    llm = ScriptedLLM([_call("ingest_source"), _call("forecast_generators"), Reply("AGR-P3: 3.75 h.")])
    result, rec = _turn(llm, ctx)

    assert rec.started == ["ingest_source", "forecast_generators"]
    assert all(error is None for _, error in rec.finished)
    tool_msg = json.loads(llm.requests[2][-1]["content"])
    assert "3.75" in tool_msg["wynik"]
    assert all(len(ref) == len("ev:") + 8 for ref in tool_msg["zrodla"])
    assert result.text.startswith("AGR-P3: 3.75 h.")
    assert "Źródła:" in result.text


def test_node_decides_tool_set():
    assert set(tools_for("gmina")) == {
        "ingest_source", "import_bundle", "find_blocked_resources", "forecast_generators",
        "propose_fuel_plan", "approve_plan", "record_delivery", "fuel_ledger",
    }
    assert set(tools_for("stacja-orlik")) == {"ingest_source", "preview_export", "export_bundle"}


def test_step_limit_forces_answer_without_tools(ctx):
    llm = ScriptedLLM([_call("fuel_ledger")] * MAX_STEPS + [Reply("Brak tankowań.")])
    result, rec = _turn(llm, ctx)

    assert len(rec.started) == MAX_STEPS
    assert result.text.startswith("Brak tankowań.")
    assert "limit kroków" in llm.requests[-1][-1]["content"]


def test_permission_tool_is_refused(ctx):
    llm = ScriptedLLM([_call("approve_plan", plan_id="plan-x"), Reply("Potrzebna zgoda.")])
    _, rec = _turn(llm, ctx)

    assert rec.finished[0][1] == PERMISSION_PENDING
    assert ctx.store.all(subject="plan_paliwowy") == []


@pytest.mark.parametrize(
    "call, fragment",
    [
        (_call("no_such_tool"), "Nie ma narzędzia"),
        (_call("propose_fuel_plan", hours=-1), "Złe argumenty"),
        (_call("ingest_source", path="../../etc/passwd"), "poza katalog"),
        (_call("record_delivery", plan_id="plan-x", generator_id="AGR-P3", liters=10), "plan-x"),
    ],
)
def test_tool_errors_are_reported_to_llm(ctx, call, fragment):
    llm = ScriptedLLM([call, Reply("Nie udało się.")])
    _, rec = _turn(llm, ctx)

    assert fragment in rec.finished[0][1]
    assert fragment in json.loads(llm.requests[1][-1]["content"])["blad"]


def test_cancel_stops_before_next_llm_call(ctx):
    cancelled = threading.Event()
    cancelled.set()
    result, rec = _turn(ScriptedLLM([_call("fuel_ledger")]), ctx, cancelled=cancelled)

    assert result.stop_reason == "cancelled"
    assert rec.started == []


def test_numbers_typed_by_operator_are_not_flagged(ctx):
    result, _ = _turn(ScriptedLLM([Reply("Przyjąłem: 120 l dla AGR-P3.")]), ctx, text="zatankowali 120 l do AGR-P3")

    assert "niezweryfikowane" not in result.text
