"""#156: Air na węźle placówki innej niż stacja (apteka): narzędzia z profilu, karta v2, własny stan, --keys-dir."""

import shutil
from datetime import datetime
from pathlib import Path

import pytest

from golab.acp.facility import facility_status
from golab.acp.tools import NoInput, SourceInput, ToolContext, ToolError, own_source, tools_for
from golab.cli import build_parser
from golab.events.store import EventStore
from golab.sync.bundle import ALLOW_UNSIGNED_ENV
from golab.sync.crypto import generate_keys, trust

REPO = Path(__file__).resolve().parents[2]
NODE = "apteka-lipowa"
CARD = f"data/gmina_v2/placowki/{NODE}.xlsx"
NOW = datetime.fromisoformat("2026-12-06T08:15:00").astimezone()


@pytest.fixture
def apteka(tmp_path):
    root = tmp_path / "apteka"
    shutil.copytree(REPO / "config/profiles", root / "config/profiles")
    (root / CARD).parent.mkdir(parents=True)
    shutil.copy(REPO / CARD, root / CARD)
    store = EventStore(tmp_path / "apteka.db", NODE)
    yield ToolContext(store=store, node=NODE, root=root, operator="kierowniczka")
    store.close()


def _ingest(ctx):
    return tools_for(ctx.node)["ingest_source"].run(ctx, SourceInput())


def test_facility_gets_facility_tools_station_and_gmina_unchanged():
    assert set(tools_for(NODE)) == {"ingest_source", "facility_status", "preview_export", "export_bundle", "audit_log", "show_source"}
    assert set(tools_for("stacja-orlik")) == {"ingest_source", "preview_export", "export_bundle", "audit_log", "show_source"}
    assert "facility_status" not in tools_for("gmina")
    assert "stacj" not in tools_for(NODE)["preview_export"].description


def test_default_source_is_the_facility_card():
    assert own_source(NODE, REPO) == CARD
    assert own_source("stacja-orlik", REPO) == "data/stacja_orlik/stany.xlsx"
    assert own_source("gmina", REPO) == "data/gmina/agregaty.xlsx"


def test_ingest_without_path_reads_the_card(apteka):
    result = _ingest(apteka)
    assert result.data["file"] == CARD
    assert {apteka.store.get(i).subject for i in result.event_ids} == {"stan_placowki", "zapas", "potrzeba"}


def test_source_option_overrides_default_path(apteka):
    live = "var/karta/apteka-lipowa.xlsx"
    (apteka.root / live).parent.mkdir(parents=True)
    shutil.move(apteka.root / CARD, apteka.root / live)
    with pytest.raises(ToolError, match="Nie ma pliku"):
        _ingest(apteka)
    apteka.source = live
    assert _ingest(apteka).data["file"] == live


def test_facility_status_shows_fridge_cold_and_need_without_private_fields(apteka):
    _ingest(apteka)
    result = facility_status(apteka, NoInput(), now=NOW)
    text = result.summary
    assert "lodowka_dziala=NIE" in text and "temperatura_lodowki_c=6" in text
    # Termin chłodu zależy od zegara (odczyt z dnia demo bywa „z przyszłości”), więc sprawdzamy tylko zgłoszone 4.5 h.
    assert "chlod (apteka-lipowa): wystarczy do" in text and "4.5 h" in text
    assert "moc_kw_min=1" in text
    assert "sprzedaz" not in text and "uzasadnienie" not in text and "pacjent" not in text
    assert "sprzedaz" not in str(result.data) and "uzasadnienie" not in str(result.data)
    subjects = {apteka.store.get(i).subject for i in result.event_ids}
    assert subjects == {"stan_placowki", "zapas", "potrzeba"}
    assert all(f"[ev:{i[:8]}]" in text for i in result.event_ids)


def test_facility_status_without_data_says_what_to_do(apteka):
    assert "ingest_source" in facility_status(apteka, NoInput(), now=NOW).summary


def test_facility_status_warns_about_stale_state(apteka):
    _ingest(apteka)
    later = datetime.fromisoformat("2026-12-07T12:00:00").astimezone()
    assert "może być nieaktualny" in facility_status(apteka, NoInput(), now=later).summary


def test_export_uses_keys_dir_and_talks_about_facility(apteka, monkeypatch):
    monkeypatch.delenv(ALLOW_UNSIGNED_ENV, raising=False)
    _ingest(apteka)
    apteka.keys_dir = Path("var/laptop_a/keys")
    with pytest.raises(ToolError, match="var/laptop_a/keys"):
        tools_for(NODE)["export_bundle"].run(apteka, NoInput())

    keys = apteka.root / apteka.keys_dir
    generate_keys(NODE, keys)
    trust("gmina", generate_keys("gmina", apteka.root / "gmina_keys").public, keys / "trusted.json")
    approval = tools_for(NODE)["export_bundle"].run(apteka, NoInput())
    assert "Podpisany kluczem apteka-lipowa" in approval.text
    assert "sprzedaz" in approval.text.split("Zostają w placówce")[1]
    assert (apteka.root / approval.on_allow().summary.split()[1].rstrip(".")).is_file()


def test_cli_accepts_keys_dir_and_source():
    args = build_parser().parse_args(
        ["acp", "--node", NODE, "--db", "var/a.db", "--keys-dir", "var/laptop_a/keys", "--source", "var/karta/a.xlsx"]
    )
    assert (args.keys_dir, args.source) == (Path("var/laptop_a/keys"), "var/karta/a.xlsx")


def test_facility_hint_only_in_facility_prompt(apteka):
    from golab.acp.loop import FACILITY_HINT, SYSTEM_PROMPT, _system_prompt

    assert FACILITY_HINT in _system_prompt(apteka, tools_for(NODE))
    station = ToolContext(store=apteka.store, node="stacja-orlik", root=apteka.root, operator="w")
    assert _system_prompt(station, tools_for("stacja-orlik")) == SYSTEM_PROMPT.format(node="stacja-orlik")
