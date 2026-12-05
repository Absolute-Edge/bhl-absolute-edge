"""#60 B4: awaria modelu w trakcie tury kończy się odpowiedzią z wyników narzędzi, nie „Błędem agenta”."""

from pathlib import Path

import pytest

from golab.acp.loop import BAD_OUTPUT, OLD_RESULT, TEMPLATE_NOTE, run_turn
from golab.acp.tools import ToolContext, tools_for
from golab.audit.blackbox import BlackBox
from golab.llm.client import LLMBadOutput, LLMTimeout, LLMUnavailable, Reply, ToolCall
from golab.llm.smoke import _seed

REPO = Path(__file__).resolve().parents[2]


class FlakyLLM:
    """Kolejne odpowiedzi albo wyjątki z listy; zapisuje, co dostał model."""

    model = "flaky"

    def __init__(self, steps):
        self.steps = list(steps)
        self.requests = []

    def chat(self, messages, tools=None):
        self.requests.append(list(messages))
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


class Quiet:
    def tool_started(self, call_id, tool, name, args): ...

    def tool_finished(self, call_id, result, error): ...

    def request_permission(self, call_id, approval): ...


@pytest.fixture
def gmina(tmp_path):
    store = _seed(tmp_path, REPO, "gmina")
    box = BlackBox(tmp_path / "audit.db", "gmina")
    yield ToolContext(store=store, node="gmina", root=REPO, operator="wojt", box=box)
    box.close()
    store.close()


def _turn(llm, ctx, text="Które agregaty skończą się najszybciej?"):
    return run_turn(llm, tools_for("gmina"), ctx, ctx.box, "s", [], text, Quiet())


FORECAST = Reply("", [ToolCall("forecast_generators", {})])


def test_bad_tool_call_is_retried_once_with_hint(gmina):
    llm = FlakyLLM([LLMBadOutput("error parsing tool call"), FORECAST, Reply("AGR-P3 pierwszy.")])
    result = _turn(llm, gmina)

    assert llm.requests[1][-1]["content"] == BAD_OUTPUT
    assert [r.summary for r in result.results][-1].startswith("Agregaty")
    assert result.text.startswith("AGR-P3 pierwszy.")


def test_bad_tool_call_twice_without_results_reaches_operator(gmina):
    llm = FlakyLLM([LLMBadOutput("a"), LLMBadOutput("b")])

    with pytest.raises(LLMBadOutput):
        _turn(llm, gmina)


@pytest.mark.parametrize(
    "failure, reason",
    [
        (LLMTimeout("t"), "nie odpowiedział na czas"),
        (LLMBadOutput("p"), "dwa razy zwrócił wywołanie narzędzia"),
        (LLMUnavailable("x"), "przestał odpowiadać"),
    ],
)
def test_failure_after_tool_gives_answer_from_tool_results(gmina, failure, reason):
    steps = [FORECAST, failure] + ([LLMBadOutput("p2")] if isinstance(failure, LLMBadOutput) else [])
    result = _turn(FlakyLLM(steps), gmina)

    forecast = result.results[-1]
    assert reason in result.text and TEMPLATE_NOTE in result.text
    assert forecast.summary in result.text
    assert result.verified
    assert "Źródła:" in result.text


def test_empty_final_answer_gives_template(gmina):
    result = _turn(FlakyLLM([FORECAST, Reply("  ")]), gmina)

    assert "nie zwrócił tekstu odpowiedzi" in result.text
    assert result.results[-1].summary in result.text
    assert result.history[-1]["content"] == "Odpowiedziałem na podstawie wyniku forecast_generators."
    assert result.history[2]["content"] == OLD_RESULT


def test_failed_correction_keeps_first_answer(gmina):
    llm = FlakyLLM([FORECAST, Reply("AGR-P3 ma 999 h."), LLMTimeout("t")])
    result = _turn(llm, gmina)

    assert result.text.startswith("AGR-P3 ma 999 h.")
    assert "⚠ niezweryfikowane" in result.text
    assert not result.verified
