from datetime import datetime, timedelta, timezone

from golab.logistics import match_resources

CET = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 6, 8, 15, tzinfo=CET)


def _need(id_, node, **value):
    return {"id": id_, "node": node, **value}


def _offer(id_, node, zasob="agregat", ilosc=1, jm="szt", moc=30, **value):
    return {"id": id_, "node": node, "zasob": zasob, "ilosc_oferowana": ilosc, "jm": jm, "moc_kw": moc, **value}


def test_suw1_feasible_generator_wins_over_closer_weak_one():
    need = _need("need-suw1-aaaa", "wodociag", kategoria="agregat", moc_kw_min=25, termin="2026-12-06T12:00:00+01:00")
    offers = [
        _offer("off-bud-bbbb", "budowlana-polna", moc=30, dostepne_do="2026-12-06T16:00:00+01:00"),
        _offer("off-osp-cccc", "osp", moc=12),
    ]
    travel = {("budowlana-polna", "wodociag"): 40, ("osp", "wodociag"): 10}

    result = match_resources([need], offers, travel, now=NOW)

    assert len(result.data["przydzialy"]) == 1
    przydzial = result.data["przydzialy"][0]
    assert przydzial["zasob"] == "agregat"
    assert przydzial["od"] == "budowlana-polna"
    assert przydzial["do"] == "wodociag"
    assert przydzial["ilosc"] == 1
    assert przydzial["jm"] == "szt"
    assert result.data["niezaspokojone"] == []
    assert any("12 kW < 25 kW" in o["powod"] for o in result.data["odrzucone"])
    assert any("16:00" in w for w in result.data["ostrzezenia"])
    assert "[ev:need-suw]" in result.summary
    assert "need-suw1-aaaa" in result.event_ids
    assert "off-bud-bbbb" in result.event_ids


def test_conflict_first_need_gets_the_only_generator():
    needs = [
        _need("need-w-0001", "wodociag", kategoria="agregat", moc_kw_min=20, termin="2026-12-06T18:00:00+01:00"),
        _need("need-d-0002", "dps", kategoria="agregat", moc_kw_min=20, termin="2026-12-06T18:00:00+01:00"),
    ]
    offers = [_offer("off-gen-0003", "baza", moc=30)]
    travel = {("baza", "wodociag"): 10, ("baza", "dps"): 10}

    result = match_resources(needs, offers, travel, now=NOW)

    assert [p["do"] for p in result.data["przydzialy"]] == ["wodociag"]
    unmet = result.data["niezaspokojone"]
    assert len(unmet) == 1
    assert unmet[0]["node"] == "dps"
    assert "już przydzielony" in unmet[0]["powod"]


def test_expired_offer_is_not_allocated():
    need = _need("need-exp-0001", "wodociag", kategoria="agregat", moc_kw_min=25, termin="2026-12-06T12:00:00+01:00")
    offers = [_offer("off-exp-0002", "baza", moc=30, dostepne_do="2026-12-06T07:00:00+01:00")]
    travel = {("baza", "wodociag"): 10}

    result = match_resources([need], offers, travel, now=NOW)

    assert result.data["przydzialy"] == []
    assert len(result.data["niezaspokojone"]) == 1
    assert "wygasła" in result.data["niezaspokojone"][0]["powod"]


def test_arrival_after_termin_is_rejected():
    need = _need("need-term-0001", "wodociag", kategoria="agregat", moc_kw_min=25, termin="2026-12-06T09:15:00+01:00")
    offers = [_offer("off-term-0002", "baza", moc=30)]
    travel = {("baza", "wodociag"): 120}

    result = match_resources([need], offers, travel, now=NOW)

    assert result.data["przydzialy"] == []
    assert "po terminie" in result.data["niezaspokojone"][0]["powod"]


def test_divisible_fuel_is_split_and_never_exceeds_offer():
    offers = [{"id": "off-on-0001", "node": "stacja-orlik", "zasob": "ON", "ilosc_oferowana": 500, "jm": "l", "moc_kw": None}]
    needs = [
        _need("need-szp-0001", "szpital", kategoria="ON", ilosc=300, jm="l", moc_kw_min=None),
        _need("need-dps-0002", "dps", kategoria="ON", ilosc=300, jm="l", moc_kw_min=None),
    ]
    travel = {("stacja-orlik", "szpital"): 10, ("stacja-orlik", "dps"): 10}

    result = match_resources(needs, offers, travel, now=NOW)

    ilosci = {p["do"]: p["ilosc"] for p in result.data["przydzialy"]}
    assert ilosci == {"szpital": 300, "dps": 200}
    assert sum(p["ilosc"] for p in result.data["przydzialy"]) == 500
    unmet = result.data["niezaspokojone"]
    assert len(unmet) == 1
    assert unmet[0]["node"] == "dps"
    assert unmet[0]["brakuje"] == 100
    assert "brakuje 100 l" in unmet[0]["powod"]


def test_unconfirmed_offer_makes_plan_conditional():
    need = _need("need-cond-0001", "wodociag", kategoria="agregat", moc_kw_min=25)
    travel = {("baza", "wodociag"): 10}

    unconfirmed = _offer("off-cond-0002", "baza", moc=30, potwierdzona=False)
    data = match_resources([need], [unconfirmed], travel, now=NOW).data
    assert data["warunkowy"] is True
    assert any("warunkowy" in w for w in data["ostrzezenia"])

    confirmed = _offer("off-cond-0003", "baza", moc=30)
    data = match_resources([need], [confirmed], travel, now=NOW).data
    assert data["warunkowy"] is False


def test_result_shape_for_allocated_and_unmet_items():
    needs = [
        _need("need-shp-0001", "wodociag", kategoria="agregat", moc_kw_min=25),
        _need("need-shp-0002", "szpital", kategoria="agregat", moc_kw_min=50),
    ]
    offers = [_offer("off-shp-0003", "baza", moc=30)]
    travel = {("baza", "wodociag"): 10, ("baza", "szpital"): 10}

    data = match_resources(needs, offers, travel, now=NOW).data

    assert len(data["przydzialy"]) == 1
    for przydzial in data["przydzialy"]:
        assert {"zasob", "do", "ilosc", "jm"} <= set(przydzial)
    assert len(data["niezaspokojone"]) == 1
    for item in data["niezaspokojone"]:
        assert "potrzeba" in item
        assert item["powod"]


def test_unreachable_pair_is_reported_as_no_route():
    need = _need("need-dojazd-0001", "wodociag", kategoria="agregat", moc_kw_min=25)
    offers = [_offer("off-dojazd-0002", "baza", moc=30)]

    result = match_resources([need], offers, {}, now=NOW)

    assert result.data["przydzialy"] == []
    assert "brak dojazdu" in result.data["niezaspokojone"][0]["powod"]


def test_power_need_without_connection_gets_no_generator():
    need = _need("need-przyl-0001", "wodociag", kategoria="agregat", moc_kw_min=25, przylacze=False)
    offers = [_offer("off-przyl-0002", "baza", moc=30)]
    travel = {("baza", "wodociag"): 10}

    result = match_resources([need], offers, travel, now=NOW)

    assert result.data["przydzialy"] == []
    assert "brak przyłącza" in result.data["niezaspokojone"][0]["powod"]


def test_callable_travel_is_used():
    need = _need("need-call-0001", "wodociag", kategoria="agregat", moc_kw_min=25)
    offers = [_offer("off-call-0002", "baza", moc=30)]

    result = match_resources([need], offers, lambda od, do: 15, now=NOW)

    przydzial = result.data["przydzialy"][0]
    assert datetime.fromisoformat(przydzial["przyjazd"]) == NOW + timedelta(minutes=15)


def test_same_node_offer_has_zero_travel_without_lookup():
    need = _need("need-same-0001", "wodociag", kategoria="agregat", moc_kw_min=25)
    offers = [_offer("off-same-0002", "wodociag", moc=30)]

    result = match_resources([need], offers, {}, now=NOW)

    przydzial = result.data["przydzialy"][0]
    assert datetime.fromisoformat(przydzial["przyjazd"]) == NOW


def test_offer_expiring_before_arrival_is_rejected():
    need = _need("need-okno-0001", "wodociag", kategoria="agregat", moc_kw_min=25)
    offers = [_offer("off-okno-0002", "baza", moc=30, dostepne_do="2026-12-06T08:30:00+01:00")]
    travel = {("baza", "wodociag"): 30}

    result = match_resources([need], offers, travel, now=NOW)

    assert result.data["przydzialy"] == []
    assert "wygasa" in result.data["niezaspokojone"][0]["powod"]


def test_too_weak_generator_reason_wins_over_already_allocated():
    needs = [
        _need("need-apt-0001", "apteka", kategoria="agregat", moc_kw_min=1),
        _need("need-suw-0002", "wodociag", kategoria="agregat", moc_kw_min=25),
    ]
    offers = [_offer("off-osp-0003", "osp", moc=12), _offer("off-bud-0004", "budowlana-polna", moc=30)]
    travel = {("osp", "apteka"): 5, ("budowlana-polna", "apteka"): 30, ("osp", "wodociag"): 5,
              ("budowlana-polna", "wodociag"): 30}

    data = match_resources(needs, offers, travel, now=NOW).data

    assert any(o["powod"] == "agregat osp 12 kW < 25 kW" for o in data["odrzucone"])
