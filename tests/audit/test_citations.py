from datetime import UTC, datetime, timedelta

import pytest

from golab.audit.citations import finalize_answer, numbers_in, validate_answer
from golab.events.store import EventStore
from golab.schemas import Source, ToolResult, make_event

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path):
    s = EventStore(tmp_path / "gmina.db", node="gmina")
    s.append(make_event("stacja-orlik", 1, "status", "stan_stacji", {"paliwo_on_litry": 8000.0},
                        Source(file="data/stacja_orlik/stany.xlsx", locator="Stany!A2:C9"), "k", ts=NOW - timedelta(hours=3)))
    s.append(make_event("gmina", 1, "status", "agregat", {"id": "AGR-P3", "paliwo_litry": 30.0, "spalanie_l_h": 8.0},
                        Source(file="data/gmina/agregaty.xlsx", locator="Agregaty!A2:I2"), "k", ts=NOW - timedelta(minutes=20)))
    yield s
    s.close()


@pytest.fixture
def results(store):
    station, p3 = store.all(node="stacja-orlik")[0], store.all(node="gmina")[0]
    return [
        ToolResult(summary=f"Zablokowane paliwo: 8000 l ON [ev:{station.id[:8]}]", data={"on": 8000.0}, event_ids=[station.id]),
        ToolResult(summary="1. AGR-P3: 3.75 h", data={"generators": [{"id": "AGR-P3", "hours_left": 3.75, "paliwo_litry": 30.0}]}, event_ids=[p3.id]),
    ]


def _ids(store):
    return store.all(node="stacja-orlik")[0].id, store.all(node="gmina")[0].id


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Na stacji jest 8000 l i 8 000 l.", [8000.0, 8000.0]),
        ("Paliwa na 3,75 h albo 3.75 h.", [3.75, 3.75]),
        ("AGR-P3 i PLAN-e447cd86 nie są liczbami, 2 h już tak.", [2.0]),
        ("Ujemne -5 l.", [-5.0]),
    ],
)
def test_numbers_in_text(text, expected):
    assert numbers_in(text) == expected


def test_answer_with_numbers_from_tools_and_existing_refs_is_valid(store, results):
    station_id, p3_id = _ids(store)
    text = f"Stacja ma 8000 l ON [ev:{station_id[:8]}]. AGR-P3 wystarczy na 3,75 h [ev:{p3_id[:8]}]."

    v = validate_answer(text, results, store)

    assert v.ok and v.unknown_numbers == [] and v.unknown_refs == []
    assert v.cited_ids == [station_id, p3_id]


def test_number_outside_tool_results_is_flagged(store, results):
    v = validate_answer("AGR-P3 wystarczy na 4,5 h.", results, store)
    assert not v.ok and v.unknown_numbers == ["4,5"]


def test_reference_to_missing_event_is_flagged(store, results):
    v = validate_answer("8000 l [ev:deadbeef].", results, store)
    assert not v.ok and v.unknown_refs == ["deadbeef"]


def test_numbers_from_operator_prompt_can_be_allowed(store, results):
    assert validate_answer("Plan na 3 h.", results, store, allowed=[3]).ok


def test_finalize_retries_once_with_feedback_then_passes(store, results):
    calls = []

    def llm(feedback):
        calls.append(feedback)
        return "AGR-P3: 4,5 h." if feedback is None else "AGR-P3: 3,75 h."

    answer = finalize_answer(llm, results, store, now=NOW)

    assert len(calls) == 2 and "4,5" in calls[1]
    assert answer.verified
    assert answer.text.startswith("AGR-P3: 3,75 h.")
    assert "⚠" not in answer.text


def test_finalize_marks_unverified_after_second_failure(store, results):
    answer = finalize_answer(lambda feedback: "AGR-P3: 4,5 h, a stacja ma 9000 l.", results, store, now=NOW)

    assert not answer.verified
    assert "⚠ niezweryfikowane: 4,5, 9000" in answer.text


def test_finalize_adds_sources_section_with_file_locator_node_and_age(store, results):
    station_id, p3_id = _ids(store)
    answer = finalize_answer(lambda f: f"8000 l ON [ev:{station_id[:8]}].", results, store, now=NOW)

    sources = answer.text.split("Źródła:")[1]
    assert f"ev:{station_id[:8]} → data/stacja_orlik/stany.xlsx, Stany!A2:C9, stacja-orlik, 3 h temu" in sources
    assert p3_id[:8] not in sources  # cytujemy to, na co odpowiedź się powołuje


def test_sources_fall_back_to_tool_events_when_answer_cites_nothing(store, results):
    station_id, p3_id = _ids(store)
    answer = finalize_answer(lambda f: "AGR-P3: 3,75 h.", results, store, now=NOW)

    sources = answer.text.split("Źródła:")[1]
    assert f"ev:{p3_id[:8]} → data/gmina/agregaty.xlsx, Agregaty!A2:I2, gmina, 20 min temu" in sources
    assert station_id[:8] in sources


@pytest.mark.parametrize("ref", ["brak danych", "wynik", "", "12", "xyz-123", "abc"])
def test_pseudo_citation_without_valid_hex_id_is_flagged(store, results, ref):
    v = validate_answer(f"8000 l [ev:{ref}].", results, store)
    assert not v.ok and v.unknown_refs == [ref]


def test_pseudo_citation_is_reported_in_unverified_note(store, results):
    answer = finalize_answer(lambda f: "Brak agregatów [ev:brak danych].", results, store, now=NOW)
    assert not answer.verified
    assert "⚠ niezweryfikowane: ev:brak danych" in answer.text


@pytest.mark.parametrize("sep", [", ev:", ",ev:", "; ev:", ", "])
def test_several_citations_in_one_bracket_are_accepted(store, results, sep):
    station_id, p3_id = _ids(store)
    v = validate_answer(f"8000 l i 3,75 h [ev:{station_id[:8]}{sep}{p3_id[:8]}].", results, store)
    assert v.ok and v.cited_ids == [station_id, p3_id]


def test_one_bad_citation_in_a_list_is_flagged_alone(store, results):
    station_id, _ = _ids(store)
    v = validate_answer(f"8000 l [ev:{station_id[:8]}, ev:wynik].", results, store)
    assert not v.ok and v.unknown_refs == ["wynik"] and v.cited_ids == [station_id]


# #224: zielony znaczek przy odpowiedzi bez żadnego źródła podważa zasadę „każdy fakt ma źródło”.
ERR = ["Nie ma wpisu ev:276c154d"]


def test_fact_without_sources_after_failed_tool_is_unverified(store):
    answer = finalize_answer(lambda f: "Lodówka w aptece nie działa, bo nie ma prądu.", [], store, now=NOW, tool_errors=ERR)
    assert not answer.verified
    assert any("brak źródła" in p for p in answer.problems)
    assert "Źródła: brak" in answer.text


def test_retry_after_failed_tool_can_admit_no_data(store):
    answers = iter(["Lodówka w aptece nie działa.", "Brak danych o lodówce w aptece."])
    feedback = []
    answer = finalize_answer(lambda f: feedback.append(f) or next(answers), [], store, now=NOW, tool_errors=ERR)
    assert answer.verified
    assert "brak danych" in feedback[1]


def test_answer_without_tool_errors_needs_no_citation(store):
    # Np. „Gotowe.” po udanym narzędziu albo potwierdzenie liczb wpisanych przez operatora.
    assert finalize_answer(lambda f: "Gotowe.", [], store, now=NOW).verified


def test_failed_tool_next_to_tool_with_events_keeps_them_as_sources(store, results):
    v = validate_answer("Dystrybutor na stacji nie działa.", results, store, tool_errors=ERR)
    assert v.ok


@pytest.mark.parametrize(
    "text",
    ["Brak danych o wolnych łóżkach w szpitalu.", "?", "Nie mam danych o tym.", "Nie ma informacji o łóżkach szpitala."],
)
def test_no_data_answer_after_failed_tool_stays_verified(store, text):
    assert finalize_answer(lambda f: text, [], store, now=NOW, tool_errors=ERR).verified
