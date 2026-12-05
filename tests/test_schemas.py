from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from golab.schemas import EventType, Source, make_event

SRC = Source(file="data/stacja_orlik/stany.xlsx", locator="Stany!A2:C9")
VALUE = {"paliwo_on_litry": 8000.0, "dystrybutor_dziala": False}


def test_same_content_gives_same_id_regardless_of_seq_and_time():
    a = make_event("stacja-orlik", 1, "status", "stan_stacji", VALUE, SRC, "kierownik", ts=datetime(2026, 12, 5, 9, tzinfo=UTC))
    b = make_event("stacja-orlik", 7, EventType.status, "stan_stacji", dict(reversed(VALUE.items())), SRC, "kierownik")
    assert a.id == b.id


@pytest.mark.parametrize(
    "change",
    [
        {"node": "gmina"},
        {"type": "need"},
        {"subject": "agregat"},
        {"value": {**VALUE, "paliwo_on_litry": 7999.0}},
        {"source": Source(file=SRC.file, locator="Stany!A2:C10")},
    ],
)
def test_different_content_or_source_gives_different_id(change):
    base = dict(node="stacja-orlik", seq=1, type="status", subject="stan_stacji", value=VALUE, source=SRC, author="kierownik")
    assert make_event(**base).id != make_event(**{**base, **change}).id


def test_rejects_unknown_fields_and_invalid_seq():
    event = make_event("gmina", 1, "status", "agregat", {}, SRC, "operator")
    with pytest.raises(ValidationError):
        type(event).model_validate({**event.model_dump(), "extra": 1})
    with pytest.raises(ValidationError):
        type(event).model_validate({**event.model_dump(), "seq": 0})
