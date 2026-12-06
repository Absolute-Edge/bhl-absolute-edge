"""#170: gmina widzi stan placówek z pakietów – paliwo stacji, zapasy z ilością, potrzeby – z cytatami."""

from datetime import datetime
from pathlib import Path

import pytest

from golab.acp.facility import municipality_status
from golab.acp.tools import NodeInput, ToolContext, ToolError, tools_for
from golab.events.store import EventStore
from golab.llm import dialogs
from golab.llm.smoke import allow_unsigned

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def gmina(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("gmina_v2")
    with allow_unsigned():
        db = dialogs._prepare("v2", tmp, "gmina", REPO)
    store = EventStore(db, "gmina")
    yield ToolContext(store=store, node="gmina", root=tmp, operator="wójt")
    store.close()


def test_station_fuel_by_short_name(gmina):
    text = municipality_status(gmina, NodeInput(node="Orlik")).summary
    assert "(stacja-orlik)" in text
    assert "paliwo_on_litry=25000" in text and "paliwo_pb_litry=18000" in text and "dystrybutor_dziala=NIE" in text
    assert "_pochodzi_z" not in text and "stacja-bor" not in text


def test_stock_without_burn_rate_still_shows_amount(gmina):
    text = municipality_status(gmina, NodeInput(node="apteka lipowa")).summary
    assert "insulina (apteka-lipowa): 140 op., do kiedy wystarczy: ?" in text
    assert "chlod (apteka-lipowa): wystarczy do" in text and "Potrzeba apteka-lipowa:" in text


def test_every_line_is_cited_and_all_facilities_by_default(gmina):
    result = municipality_status(gmina, NodeInput())
    assert {"stacja-orlik", "apteka-lipowa", "wodociag", "dps-lesna"} <= set(result.data["placowki"])
    assert "gmina" not in result.data["placowki"]
    lines = [line for line in result.summary.splitlines() if not line.startswith("Ostrzeżenia")]
    assert all("[ev:" in line for line in lines)
    assert all(f"[ev:{i[:8]}]" in result.summary for i in result.event_ids)


def test_unknown_facility_lists_known_ones(gmina):
    with pytest.raises(ToolError, match="stacja-orlik"):
        municipality_status(gmina, NodeInput(node="szpital powiatowy"))


def test_stale_state_is_flagged(gmina):
    later = datetime.now().astimezone().replace(microsecond=0)
    later = later.replace(year=later.year + 1)
    assert "Ostrzeżenia" in municipality_status(gmina, NodeInput(node="dps"), now=later).summary


def test_only_gmina_has_the_tool():
    assert "facilities_status" in tools_for("gmina")
    assert "facilities_status" not in tools_for("apteka-lipowa") and "facilities_status" not in tools_for("stacja-orlik")


def test_registry_facility_without_bundle_gets_question_mark_and_radio_reports(gmina):
    text = municipality_status(gmina, NodeInput(node="szpital")).summary
    assert text.startswith("Brak pakietu z Szpital Wojewódzki w Chełmie (szpital-pow): stan ?, kanał kontaktu: radio [ev:")
    assert "prad_sieciowy=NIE" in text and "według meldunku szpitala szpital-pow przez radio, przekazał dyżurny" in text
    assert "łóżk" not in text


def test_conflicting_reports_give_both_values_and_the_accepted_one(gmina):
    line = next(x for x in municipality_status(gmina, NodeInput(node="szpital")).summary.splitlines() if "paliwo_l" in x)
    assert line.startswith("Meldunek szpital-pow") and "paliwo_l=530 l" in line
    assert "radio 530 l (dyżurny, pewność średnia) [ev:" in line and "telefon 600 l (administracja, pewność średnia) [ev:" in line
    assert "przyjęliśmy 530 l" in line


def test_package_state_says_where_it_came_from(gmina):
    line = next(x for x in municipality_status(gmina, NodeInput(node="apteka")).summary.splitlines() if x.startswith("Stan "))
    assert "z pakietu placówki apteka-lipowa (apteka-lipowa.golab)" in line and "pewność" in line and line.endswith("]")


def test_state_line_names_the_facility_from_the_registry(gmina):
    """#227: sam węzeł w „Stan …” sprawiał, że Bielik powtarzał nazwę z pytania zamiast nazwy z rejestru."""
    name = next(e.value["nazwa"] for e in gmina.store.all(node="gmina") if e.subject == "placowka_rejestr" and e.value.get("id") == "stacja-orlik")
    text = municipality_status(gmina, NodeInput(node="Orlik")).summary
    assert f"Stan {name} (stacja-orlik)" in text
