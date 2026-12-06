"""Lista kroków tury (session/update plan): narzędzia i zgody w kolejności wywołań, sprawdzenie cytatów na końcu (#176)."""

from pathlib import Path

import pytest

from golab.acp.loop import ALLOW, CANCELLED, REJECT, run_turn
from golab.acp.plan import (
    ANSWERED, CHECK_AHEAD, CHECKED, CHECKING, FAILED, NO_ANSWER, THINK_FIRST, THINK_NEXT, UNVERIFIED, tool_title,
)
from golab.acp.tools import ToolContext, tools_for
from golab.audit.blackbox import BlackBox
from golab.llm.client import LLMTimeout, Reply, ScriptedLLM, ToolCall
from golab.llm.smoke import _seed

REPO = Path(__file__).resolve().parents[2]


class Recorder:
    def __init__(self, decision: str = ALLOW) -> None:
        self.decision = decision
        self.started: list[str] = []

    def tool_started(self, call_id, tool, name, args):
        self.started.append(name)

    def tool_finished(self, call_id, result, error): ...

    def request_permission(self, call_id, approval):
        return self.decision


@pytest.fixture
def ctx(tmp_path):
    store = _seed(tmp_path, REPO, "gmina")
    yield ToolContext(store=store, node="gmina", root=REPO, operator="wojt")
    store.close()


def _call(name, **args):
    return Reply("", [ToolCall(name, args)])


def _plans(llm, ctx, decision=ALLOW):
    plans = []
    box = BlackBox(":memory:", ctx.node)
    try:
        result = run_turn(llm, tools_for(ctx.node), ctx, box, "s1", [], "?", Recorder(decision), on_plan=plans.append)
    finally:
        box.close()
    return result, plans


def _final(plans):
    return [(s.content, s.status) for s in plans[-1]]


def test_plan_lists_tools_in_call_order_and_citation_check_last(ctx):
    llm = ScriptedLLM([_call("forecast_generators"), _call("fuel_ledger"), Reply("Gotowe.")])
    result, plans = _plans(llm, ctx)

    assert result.verified
    assert _final(plans) == [
        (THINK_FIRST, "completed"),
        (tool_title("forecast_generators", {}), "completed"),
        (THINK_NEXT, "completed"),
        (tool_title("fuel_ledger", {}), "completed"),
        (ANSWERED, "completed"),
        (CHECKED, "completed"),
    ]
    assert _final(plans[:1]) == [(THINK_FIRST, "in_progress"), (CHECK_AHEAD, "pending")]
    assert (CHECKING, "in_progress") in _final(plans[:-1])


def test_unverified_answer_is_visible_in_plan(ctx):
    llm = ScriptedLLM([_call("forecast_generators"), Reply("Zostało 999 l.")])
    result, plans = _plans(llm, ctx)

    assert not result.verified
    assert _final(plans)[-1] == (UNVERIFIED, "completed")


@pytest.mark.parametrize("decision, word", [(ALLOW, "zatwierdził"), (REJECT, "odrzucił"), (CANCELLED, "bez decyzji")])
def test_permission_step_follows_its_tool_and_shows_decision(ctx, decision, word):
    _plans(ScriptedLLM([_call("propose_fuel_plan"), Reply("Plan gotowy.")]), ctx)
    plan_id = ctx.store.all(subject="plan_paliwowy")[-1].value["id"]
    _, plans = _plans(ScriptedLLM([_call("approve_plan", plan_id=plan_id), Reply("Bez liczb.")]), ctx, decision)

    _, tool, consent, _, check = plans[-1]
    assert tool.content.startswith(tool_title("approve_plan", {"plan_id": plan_id}))
    assert word in consent.content and consent.status == "completed" and consent.priority == "high"
    assert any(s.content.startswith("Czekam na zgodę operatora") and s.status == "in_progress" for p in plans for s in p)
    assert check.content in (CHECKED, UNVERIFIED)


def test_failed_tool_says_so_in_plan(ctx):
    _, plans = _plans(ScriptedLLM([_call("nie_ma_takiego"), Reply("Nie umiem.")]), ctx)

    assert _final(plans)[1] == (tool_title("nie_ma_takiego", {}) + FAILED, "completed")


class FailingLLM(ScriptedLLM):
    def chat(self, messages, tools=None, format=None):
        if len(self.requests) == 1:
            self.requests.append(messages)
            raise LLMTimeout("model nie odpowiedział")
        return super().chat(messages, tools, format)


def test_model_failure_is_marked_and_turn_ends_with_check(ctx):
    _, plans = _plans(FailingLLM([_call("fuel_ledger")]), ctx)

    assert _final(plans)[:3] == [
        (THINK_FIRST, "completed"), (tool_title("fuel_ledger", {}), "completed"), (THINK_NEXT + NO_ANSWER, "completed"),
    ]
    assert _final(plans)[-1][1] == "completed"


def test_without_listener_turn_works_as_before(ctx):
    box = BlackBox(":memory:", ctx.node)
    rec = Recorder()
    try:
        result = run_turn(ScriptedLLM([_call("fuel_ledger"), Reply("Gotowe.")]), tools_for(ctx.node), ctx, box, "s1", [], "?", rec)
    finally:
        box.close()
    assert rec.started == ["fuel_ledger"] and result.verified


def test_turn_result_lists_calls_problems_and_cited_sources(ctx):
    eid = ctx.store.all(subject="agregat")[0].id
    reply = f"**Wniosek:** tankuj AGR-P3.\n- AGR-P3: 3.75 h [ev:{eid[:8]}]"
    llm = ScriptedLLM([_call("forecast_generators"), _call("propose_fuel_plan", hours=-1), Reply(reply)])
    result, _ = _plans(llm, ctx)

    assert [(c.name, c.args, c.title, c.error is None) for c in result.calls] == [
        ("forecast_generators", {}, "Liczę, kiedy agregatom skończy się paliwo", True),
        ("propose_fuel_plan", {"hours": -1}, "Liczę plan paliwowy (-1 h)", False),
    ]
    assert "Złe argumenty" in result.calls[1].error
    assert all(c.ms >= 0 for c in result.calls)
    assert result.verified and result.problems == []
    assert result.cited_ids == [eid]


def test_unverified_turn_reports_problems(ctx):
    llm = ScriptedLLM([_call("forecast_generators"), Reply("AGR-P3 ma 999 l."), Reply("AGR-P3 ma 999 l.")])
    result, _ = _plans(llm, ctx)

    assert not result.verified
    assert any("999" in p for p in result.problems)
