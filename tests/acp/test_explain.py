"""#191: pochodzenie faktu słowami i explain_event na danych gmina v2 (z rejestrem służb)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from golab.acp.base import ToolError
from golab.acp.explain import FIND_ID_FIRST, ExplainInput, explain_event, find_event
from golab.acp.loop import run_turn
from golab.acp.provenance import Provenance, with_origin
from golab.acp.tools import SourceRefInput, ToolContext, tools_for
from golab.audit.blackbox import BlackBox
from golab.audit.citations import validate_answer
from golab.llm.client import Reply, ScriptedLLM, ToolCall
from golab.schemas import ToolResult

_spec = importlib.util.spec_from_file_location("v2_store", Path(__file__).resolve().parents[1] / "planning" / "v2_store.py")
_v2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_v2)


@pytest.fixture(scope="module")
def ctx(tmp_path_factory):
    store, _ = _v2.build_v2(tmp_path_factory.mktemp("v2"))
    yield ToolContext(store=store, node="gmina", root=tmp_path_factory.getbasetemp(), operator="wójt")
    store.close()


def report(store, jednostka, pole, kanal=None):
    return next(e for e in store.all() if e.value.get("jednostka") == jednostka and e.value.get("pole") == pole
                and (kanal is None or e.value.get("kanal") == kanal))


def test_report_words_name_the_service_channel_and_certainty(ctx):
    words = Provenance(ctx.store).words(report(ctx.store, "kpp", "dostepny"))
    assert words == "według meldunku policji kpp przez radio, przekazał dyżurny KPP, pewność średnia"


def test_package_and_register_words(ctx):
    prov = Provenance(ctx.store)
    pkg = next(e for e in ctx.store.all() if e.node == "apteka-lipowa" and e.subject == "stan_placowki")
    assert prov.words(pkg) == "z pakietu placówki apteka-lipowa (apteka-lipowa.golab), bez podpisu, pewność średnia"
    reg = next(e for e in ctx.store.all(subject="agregat") if e.value.get("id") == "AGR-ZK")
    assert prov.words(reg) == "z rejestru gminy (agregaty.xlsx), pewność wysoka"


def test_conflict_lists_both_values_and_the_accepted_one(ctx):
    radio = report(ctx.store, "szpital-pow", "paliwo_l", "radio")
    phone = report(ctx.store, "szpital-pow", "paliwo_l", "telefon")
    line = Provenance(ctx.store).conflict(phone.id)
    assert f"radio 530 l (dyżurny, pewność średnia) [ev:{radio.id[:8]}]" in line
    assert f"telefon 600 l (administracja, pewność średnia) [ev:{phone.id[:8]}]" in line
    assert line.endswith("przyjęliśmy 530 l (wariant ostrożniejszy).")
    assert Provenance(ctx.store).conflict(report(ctx.store, "kpp", "dostepny").id) is None


def test_with_origin_groups_citations_by_origin(ctx):
    ids = [report(ctx.store, "szpital-pow", "paliwo_l", k).id for k in ("radio", "telefon")]
    out = with_origin(ctx.store, ToolResult(summary="Paliwo szpitala.", data={}, event_ids=ids))
    lines = out.summary.splitlines()
    assert lines[0] == "Paliwo szpitala."
    assert any(x.startswith("Skąd: według meldunku szpitala szpital-pow przez radio") for x in lines)
    assert any(x.startswith("Skąd: według meldunku szpitala szpital-pow telefonicznie") for x in lines)
    assert lines[-1].startswith("Sprzeczne meldunki szpital-pow o paliwo_l")
    assert out.event_ids == ids


def test_explain_event_by_short_id_with_conflict(ctx):
    ev = report(ctx.store, "szpital-pow", "paliwo_l", "radio")
    result = explain_event(ctx, ExplainInput(ref=f"[ev:{ev.id[:8]}]"))
    lines = result.summary.splitlines()
    assert lines[0].startswith("Co: szpital-pow, stan_szpitala: paliwo_l = 530 l, pomiar ")
    assert lines[1].startswith("Skąd: według meldunku szpitala szpital-pow przez radio, przekazał dyżurny, pewność średnia.")
    assert lines[2] == "Pewność: średnia."
    assert lines[3].startswith("Sprzeczne meldunki") and lines[4].startswith("Dla gminy: ")
    assert result.event_ids[0] == ev.id and len(result.event_ids) == 2
    assert result.data["pochodzenie"]["jak"] == "radio" and result.data["pochodzenie"]["opis"] in lines[1]


def test_explained_answer_passes_the_citation_validator(ctx):
    ev = report(ctx.store, "szpital-pow", "paliwo_l", "radio")
    result = explain_event(ctx, ExplainInput(ref=ev.id))
    other = result.event_ids[1][:8]
    answer = (f"Szpital zgłosił przez radio 530 l paliwa [ev:{ev.id[:8]}], a telefonicznie 600 l [ev:{other}]; "
              f"przyjęliśmy 530 l. Pewność jest średnia.")
    assert validate_answer(answer, [result], ctx.store).ok
    assert not validate_answer(f"Szpital ma 700 l paliwa [ev:{ev.id[:8]}].", [result], ctx.store).ok


@pytest.mark.parametrize("ref, match", [("szpital", "nie jest id"), ("abc", "nie jest id"), ("ffffffff", "Nie ma wpisu")])
def test_bad_or_unknown_ref_is_a_readable_error(ctx, ref, match):
    with pytest.raises(ToolError, match=match) as err:
        find_event(ctx.store, ref)
    assert FIND_ID_FIRST in str(err.value)


class _Emit:
    def tool_started(self, *_):
        pass

    def tool_finished(self, *_):
        pass


def test_unknown_id_hints_the_lookup_and_the_answer_cites_the_package(ctx):
    """#223: Bielik wziął id z opisu narzędzia; podpowiedź prowadzi go przez facilities_status do prawdziwego wpisu."""
    fridge = next(e for e in ctx.store.all() if e.node == "apteka-lipowa" and e.subject == "stan_placowki")
    llm = ScriptedLLM([
        Reply("", [ToolCall("explain_event", {"ref": "ev:ffffffff"})]),
        Reply("", [ToolCall("facilities_status", {"node": "apteka"})]),
        Reply("", [ToolCall("explain_event", {"ref": f"ev:{fridge.id[:8]}"})]),
        Reply(f"Lodówka w aptece nie działa według pakietu apteki [ev:{fridge.id[:8]}]."),
    ])
    box = BlackBox(":memory:", "gmina")
    try:
        result = run_turn(llm, tools_for("gmina"), ctx, box, "s1", [], "Skąd wiadomo, że lodówka w aptece nie działa?", _Emit())
    finally:
        box.close()

    assert FIND_ID_FIRST in llm.requests[1][-1]["content"]
    assert "apteka-lipowa.xlsx, Stany!A2:D5" in result.text and "Źródła: brak" not in result.text


def test_show_source_in_gmina_says_where_it_came_from(ctx):
    ev = report(ctx.store, "szpital-pow", "paliwo_l", "telefon")
    text = tools_for("gmina")["show_source"].run(ctx, SourceRefInput(ref=ev.id[:8])).summary
    assert "  Skąd: według meldunku szpitala szpital-pow telefonicznie, przekazał administracja, pewność średnia." in text
    assert "przyjęliśmy 530 l" in text
