"""#225: advise na danych gminy v2 zwraca tylko źródła porad, które pokazuje (≤ 15), a nie całą migawkę."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

from golab.audit.citations import validate_answer
from golab.planning.advice import MAX_SOURCES, advise

_spec = importlib.util.spec_from_file_location("v2_store", Path(__file__).resolve().parent / "v2_store.py")
_v2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_v2)


@pytest.fixture(scope="module")
def v2(tmp_path_factory):
    store, teraz = _v2.build_v2(tmp_path_factory.mktemp("v2"))
    yield store, advise(store, teraz)
    store.close()


def test_sources_fit_on_one_screen(v2):
    _, result = v2
    assert 0 < len(result.event_ids) <= MAX_SOURCES == 15


def test_sources_come_from_shown_advice_in_queue_order(v2):
    _, result = v2
    cited = list(dict.fromkeys(z for p in result.data["porady"] for z in p["zrodla"]))
    assert [f"ev:{eid[:8]}" for eid in result.event_ids] == cited[:MAX_SOURCES]


def test_every_number_and_citation_of_every_advice_still_validates(v2):
    # Model może przepisać dowolną poradę z jej cytatami, także spoza pierwszych 15 źródeł.
    store, result = v2
    for line in re.split(r"\s(?=\d+\. )", result.summary.removeprefix("Porady: ")):
        v = validate_answer(line, [result], store)
        assert v.ok, (line, v.problems)
