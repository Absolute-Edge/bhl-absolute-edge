from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from golab.profiles import compute_offer, filter_for_export, load_profile, offer_breakdown
from golab.schemas import Source, make_event

SKLEP = Path(__file__).parents[2] / "config/profiles/sklep.yaml"
CET = timezone(timedelta(hours=1))
BASE = {"zasob": "woda butelkowana", "stan": 2400, "rezerwa_wlasna": 900, "zobowiazania": 0, "jm": "l"}


def _offer(value):
    return make_event(
        node="sklep-rynek",
        seq=1,
        type="offer",
        subject="oferta",
        value=value,
        source=Source(file="data/sklep_rynek/oferta.xlsx", locator="Oferta!A2:I2"),
        author="import",
    )


def test_reserve_is_subtracted_and_not_exported():
    out = compute_offer(BASE)
    assert out["ilosc_oferowana"] == 1500
    assert not {"stan", "rezerwa_wlasna", "zobowiazania"} & set(out)


def test_commitments_are_subtracted():
    assert compute_offer({"stan": 100, "rezerwa_wlasna": 30, "zobowiazania": 20})["ilosc_oferowana"] == 50


def test_zero_offer_not_negative():
    assert compute_offer({"stan": 500, "rezerwa_wlasna": 900})["ilosc_oferowana"] == 0


def test_expired_offer_is_zero_after_deadline_and_full_before():
    value = {**BASE, "dostepne_do": "2026-12-06T16:00:00+01:00"}
    assert compute_offer(value, datetime(2026, 12, 6, 17, 0, tzinfo=CET))["ilosc_oferowana"] == 0
    assert compute_offer(value, datetime(2026, 12, 6, 15, 0, tzinfo=CET))["ilosc_oferowana"] == 1500


def test_future_dostepne_od_does_not_zero_offer():
    value = {**BASE, "dostepne_od": "2099-01-01T00:00:00+01:00"}
    assert compute_offer(value)["ilosc_oferowana"] == 1500


def test_missing_reserve_and_commitments_count_as_zero():
    out = compute_offer({"stan": 300})
    assert out["ilosc_oferowana"] == 300


@pytest.mark.parametrize(
    "value",
    [
        {"rezerwa_wlasna": 0},  # stan brakuje
        {"stan": "dużo"},
        {"stan": True},
        {"stan": -5},
        {"stan": 100, "rezerwa_wlasna": "x"},
        {"stan": 100, "dostepne_do": "jutro"},
    ],
)
def test_invalid_offer_is_none(value):
    assert compute_offer(value) is None
    assert offer_breakdown(value) is None


def test_compute_offer_does_not_mutate_input():
    value = dict(BASE)
    compute_offer(value)
    assert value == BASE


def test_breakdown_text():
    text = offer_breakdown(BASE)
    assert "wychodzi 1500 l" in text
    assert "rezerwa 900 l" in text
    assert "wygasła" not in text


def test_breakdown_marks_expired():
    value = {**BASE, "dostepne_do": "2026-12-06T16:00:00+01:00"}
    text = offer_breakdown(value, datetime(2026, 12, 6, 17, 0, tzinfo=CET))
    assert "wychodzi 0 l" in text
    assert "wygasła 2026-12-06T16:00:00+01:00" in text


def test_filter_keeps_only_offer_fields_for_sklep():
    profile = load_profile(SKLEP)
    value = {**BASE, "moc_kw": 0, "dostepne_do": "2099-01-01T00:00:00+00:00", "warunki": "odbiór własny"}
    out = filter_for_export(_offer(value), profile)
    assert out is not None
    assert out.value["ilosc_oferowana"] == 1500
    for key in ("zasob", "jm", "dostepne_do", "warunki"):
        assert key in out.value
    for key in ("stan", "rezerwa_wlasna", "zobowiazania"):
        assert key not in out.value


def test_filter_drops_invalid_offer():
    profile = load_profile(SKLEP)
    assert filter_for_export(_offer({**BASE, "stan": "dużo"}), profile) is None
