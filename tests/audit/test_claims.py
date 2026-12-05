"""Walidator per twierdzenie (#59 B6): cytat musi pochodzić z tej tury, a liczba w zdaniu z cytatem – z tego źródła."""

from datetime import UTC, datetime, timedelta

import pytest

from golab.audit.citations import feedback_for, finalize_answer, validate_answer
from golab.events.store import EventStore
from golab.schemas import Source, ToolResult, make_event

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def _ev(store, node, seq, subject, value, file, locator, hours_ago):
    ev = make_event(node, seq, "status", subject, value, Source(file=file, locator=locator), "k", ts=NOW - timedelta(hours=hours_ago))
    store.append(ev)
    return ev


@pytest.fixture
def store(tmp_path):
    s = EventStore(tmp_path / "gmina.db", node="gmina")
    yield s
    s.close()


@pytest.fixture
def ev(store):
    old = _ev(store, "stacja-orlik", 1, "stan_stacji", {"paliwo_on_litry": 9100.0}, "data/stacja_orlik/stany.xlsx", "Stany!A2:C9", 30)
    station = _ev(store, "stacja-orlik", 2, "stan_stacji", {"paliwo_on_litry": 8000.0, "moc_przylacza_kw": 20.0},
                  "data/stacja_orlik/stany.xlsx", "Stany!A2:C9", 3)
    p3 = _ev(store, "gmina", 1, "agregat", {"id": "AGR-P3", "paliwo_litry": 30.0, "spalanie_l_h": 8.0}, "data/gmina/agregaty.xlsx", "Agregaty!A2:I2", 1)
    dps = _ev(store, "gmina", 2, "agregat", {"id": "AGR-DPS", "paliwo_litry": 18.0, "spalanie_l_h": 3.0}, "data/gmina/agregaty.xlsx", "Agregaty!A4:I4", 1)
    return {"old": old, "station": station, "p3": p3, "dps": dps}


@pytest.fixture
def results(ev):
    c = {k: f"[ev:{e.id[:8]}]" for k, e in ev.items()}
    return [
        ToolResult(summary=f"Zablokowane paliwo: stacja-orlik: 8000 l ON, przyłącze 20 kW {c['station']}.",
                   data={"blocked": [{"fuel": {"on": 8000.0}, "event_ids": [ev["station"].id]}]}, event_ids=[ev["station"].id]),
        ToolResult(summary=f"1. AGR-P3: 3.75 h (30 l / 8 l/h) {c['p3']}; 2. AGR-DPS: 6 h (18 l / 3 l/h) {c['dps']}.",
                   data={"generators": [{"id": "AGR-P3", "hours_left": 3.75}, {"id": "AGR-DPS", "hours_left": 6.0}]},
                   event_ids=[ev["p3"].id, ev["dps"].id]),
    ]


def cite(e):
    return f"[ev:{e.id[:8]}]"


def test_number_from_another_source_in_cited_sentence_is_flagged(store, results, ev):
    """Pułapka z audytu: 8000 l jest w wynikach tury, ale nie w agregacie P3 ani w wyniku, który go zwrócił."""
    v = validate_answer(f"DPS ma 8000 l {cite(ev['p3'])}.", results, store)

    assert not v.ok
    assert v.unknown_numbers == []
    assert len(v.misattributed) == 1
    assert "8000" in v.misattributed[0] and ev["p3"].id[:8] in v.misattributed[0]


def test_numbers_computed_by_the_tool_that_returned_the_event_are_accepted(store, results, ev):
    text = f"AGR-P3 wystarczy na 3,75 h {cite(ev['p3'])}. Stacja ma 8000 l ON i przyłącze 20 kW {cite(ev['station'])}."

    v = validate_answer(text, results, store)

    assert v.ok, v.problems


def test_sentence_with_several_citations_uses_all_of_them(store, results, ev):
    v = validate_answer(f"P3 ma 30 l, a DPS 18 l {cite(ev['p3'])} {cite(ev['dps'])}.", results, store)

    assert v.ok, v.problems


def test_citation_alone_after_the_sentence_still_belongs_to_it(store, results, ev):
    v = validate_answer(f"DPS ma 8000 l.\n{cite(ev['p3'])}", results, store)

    assert v.misattributed


def test_numbers_in_uncited_sentence_follow_the_turn_wide_rule(store, results, ev):
    v = validate_answer(f"Na stacji jest 8000 l. AGR-P3 wystarczy na 3.75 h {cite(ev['p3'])}.", results, store)

    assert v.ok, v.problems


def test_citation_of_existing_event_not_returned_this_turn_is_flagged(store, results, ev):
    v = validate_answer(f"Stacja ma 9100 l ON {cite(ev['old'])}.", results, store)

    assert not v.ok
    assert v.foreign_refs == [ev["old"].id[:8]]
    assert v.unknown_refs == []


def test_no_tool_results_means_every_citation_is_foreign(store, ev):
    v = validate_answer(f"AGR-P3 ma 30 l {cite(ev['p3'])}.", [], store)

    assert v.foreign_refs == [ev["p3"].id[:8]]


def test_price_question_answer_with_invented_price_is_flagged(store, results):
    v = validate_answer("Cena ON w gminie to 6,89 zł/l.", results, store)

    assert v.unknown_numbers == ["6,89"]


def test_operator_numbers_are_allowed_in_cited_sentences(store, results, ev):
    v = validate_answer(f"Zapisano 120 l dla AGR-P3 {cite(ev['p3'])}.", results, store, allowed=[120])

    assert v.ok, v.problems


def test_feedback_names_the_sentence_and_the_right_fix(store, results, ev):
    v = validate_answer(f"DPS ma 8000 l {cite(ev['p3'])}. Stan z wczoraj {cite(ev['old'])}.", results, store)

    fb = feedback_for(v)
    assert "8000" in fb and "nie pochodzi" in fb
    assert ev["old"].id[:8] in fb and "tej tury" in fb


def test_finalize_marks_misattribution_as_unverified(store, results, ev):
    bad = f"DPS ma 8000 l {cite(ev['p3'])}."

    answer = finalize_answer(lambda _: bad, results, store, now=NOW)

    assert not answer.verified
    assert "⚠ niezweryfikowane" in answer.text and "8000" in answer.text
