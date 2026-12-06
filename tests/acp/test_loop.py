import json
import shutil
import threading
from pathlib import Path

import pytest

from golab.acp.loop import (
    ALLOW,
    CANCELLED,
    MAX_STEPS,
    NO_DECISION,
    NO_TOOL,
    OLD_RESULT,
    REJECT,
    run_turn,
)
from golab.acp.tools import BundleInput, NoInput, ToolContext, ToolError, tools_for
from golab.audit.blackbox import BlackBox
from golab.events.backup import backup_dir, list_backups
from golab.cli import main
from golab.events.store import EventStore
from golab.llm.client import Reply, ScriptedLLM, ToolCall
from golab.llm.smoke import _seed
from golab.sync.bundle import MAGIC
from golab.sync.crypto import KEYS_DIR, generate_keys, trust

REPO = Path(__file__).resolve().parents[2]


class Recorder:
    def __init__(self, decision: str = ALLOW) -> None:
        self.started: list[str] = []
        self.finished: list[tuple[str, str | None]] = []
        self.asked = []
        self.decision = decision

    def tool_started(self, call_id, tool, name, args):
        self.started.append(name)

    def tool_finished(self, call_id, result, error):
        self.finished.append((call_id, error))

    def request_permission(self, call_id, approval):
        self.asked.append(approval)
        return self.decision


@pytest.fixture
def ctx(tmp_path):
    """Gmina po imporcie pakietu ze stacji i wczytaniu własnych agregatów."""
    store = _seed(tmp_path, REPO, "gmina")
    yield ToolContext(store=store, node="gmina", root=REPO, operator="wojt")
    store.close()


@pytest.fixture
def empty_gmina(tmp_path):
    store = EventStore(tmp_path / "pusta.db", "gmina")
    yield ToolContext(store=store, node="gmina", root=REPO, operator="wojt")
    store.close()


@pytest.fixture
def box(tmp_path):
    box = BlackBox(tmp_path / "audit.db", "gmina")
    yield box
    box.close()


@pytest.fixture
def station(tmp_path):
    # Własny katalog projektu, żeby eksport nie pisał do var/outbox w repo.
    root = tmp_path / "stacja"
    for name in ("config/profiles", "data/stacja_orlik"):
        shutil.copytree(REPO / name, root / name)
    store = EventStore(tmp_path / "stacja.db", "stacja-orlik")
    yield ToolContext(store=store, node="stacja-orlik", root=root, operator="wlasciciel")
    store.close()


def _turn(llm, ctx, text="?", cancelled=None, decision=ALLOW, box=None):
    rec = Recorder(decision)
    own = box is None
    box = BlackBox(":memory:", ctx.node) if own else box
    try:
        result = run_turn(llm, tools_for(ctx.node), ctx, box, "s1", [], text, rec, cancelled)
    finally:
        if own:
            box.close()
    return result, rec


def _plan_statuses(ctx):
    return [e.value["status"] for e in ctx.store.all(subject="plan_paliwowy")]


def _proposed_plan(ctx) -> str:
    _turn(ScriptedLLM([_call("propose_fuel_plan"), Reply("Plan gotowy.")]), ctx)
    return ctx.store.all(subject="plan_paliwowy")[-1].value["id"]


def _call(name, **args):
    return Reply("", [ToolCall(name, args)])


def test_tool_results_go_back_to_llm_with_short_event_ids(ctx):
    llm = ScriptedLLM([_call("forecast_generators"), Reply("AGR-P3: 3.75 h.")])
    result, rec = _turn(llm, ctx)

    assert rec.started == ["forecast_generators"]
    assert all(error is None for _, error in rec.finished)
    tool_msg = json.loads(llm.requests[1][-1]["content"])
    assert "3.75" in tool_msg["wynik"]
    assert all(len(ref) == len("ev:") + 8 for ref in tool_msg["zrodla"])
    assert result.text.startswith("AGR-P3: 3.75 h.")
    assert "Źródła:" in result.text


def test_own_excel_is_loaded_by_code_once(empty_gmina):
    llm = ScriptedLLM([_call("forecast_generators"), Reply("AGR-P3: 3.75 h.")])
    _, rec = _turn(llm, empty_gmina)
    assert rec.started == ["ingest_source", "forecast_generators"]
    assert [m["role"] for m in llm.requests[0]] == ["system", "user"]
    assert empty_gmina.store.all(node="gmina")


def test_other_own_excel_blocks_the_default_mvp_file(empty_gmina):
    # Laptop B: agregaty v2 z innego pliku niż data/gmina/agregaty.xlsx nie mogą zostać nadpisane agregatami MVP.
    from golab.schemas import Source
    empty_gmina.store.new_event("status", "agregat", {"id": "AGR-P3", "node": "wodociag"},
                                Source(file="agregaty.xlsx", locator="Agregaty!A2:K2"), "ingest_source")
    llm = ScriptedLLM([_call("forecast_generators"), Reply("Brak.")])
    _, rec = _turn(llm, empty_gmina)
    assert rec.started == ["forecast_generators"]
    assert {e.source.file for e in empty_gmina.store.all(node="gmina")} == {"agregaty.xlsx"}

    _, rec = _turn(ScriptedLLM([Reply("Bez zmian.")]), empty_gmina)
    assert rec.started == []


def test_empty_sources_tell_model_not_to_cite(ctx):
    llm = ScriptedLLM([_call("fuel_ledger"), Reply("Brak tankowań.")])
    _turn(llm, ctx)

    assert "nie dopisuj" in json.loads(llm.requests[1][-1]["content"])["zrodla"]


def test_reply_for_history_has_no_sources_footer(ctx):
    result, _ = _turn(ScriptedLLM([_call("forecast_generators"), Reply("AGR-P3: 3.75 h.")]), ctx)

    assert "Źródła:" in result.text
    assert result.reply == "AGR-P3: 3.75 h."


@pytest.mark.parametrize("own", ["Źródła: [ev:{id}]", "**Źródła:**\n- [ev:{id}] agregaty.xlsx"])
def test_model_sources_are_replaced_by_system_section(ctx, own):
    eid = ctx.store.all(subject="agregat")[0].id[:8]
    reply = "**Wniosek:** tankuj AGR-P3.\n- AGR-P3: 3.75 h [ev:" + eid + "]\n" + own.format(id=eid)
    result, _ = _turn(ScriptedLLM([_call("forecast_generators"), Reply(reply)]), ctx)

    assert result.text.count("Źródła") == 1
    assert "→ data/gmina/agregaty.xlsx, Agregaty!A" in result.text
    assert result.reply == "**Wniosek:** tankuj AGR-P3.\n- AGR-P3: 3.75 h [ev:" + eid + "]"


def test_node_decides_tool_set():
    assert set(tools_for("gmina")) == {
        "ingest_source", "import_bundle", "find_blocked_resources", "forecast_generators",
        "facilities_status", "advise", "propose_fuel_plan", "approve_plan", "record_delivery", "fuel_ledger", "audit_log", "show_source", "read_photo",
        "explain_event",
    }


def test_advise_hint_only_in_gmina_prompt(ctx):
    from golab.acp.loop import ADVISE_HINT, FACILITY_HINT, _system_prompt

    prompt = _system_prompt(ctx, tools_for("gmina"))
    assert ADVISE_HINT in prompt and FACILITY_HINT not in prompt
    assert ADVISE_HINT not in _system_prompt(ctx, tools_for("stacja-orlik"))


def test_advise_tool_answers_from_code_with_sources(ctx):
    result = tools_for("gmina")["advise"].run(ctx, NoInput())
    assert result.summary and result.event_ids
    assert set(tools_for("stacja-orlik")) == {"ingest_source", "preview_export", "export_bundle", "audit_log", "show_source"}


def test_step_limit_forces_answer_without_tools(ctx):
    llm = ScriptedLLM([_call("fuel_ledger")] * MAX_STEPS + [Reply("Brak tankowań.")])
    result, rec = _turn(llm, ctx)

    assert len(rec.started) == MAX_STEPS
    assert result.stop_reason == "max_turn_requests"
    assert result.text.startswith("Brak tankowań.")
    assert "limit kroków" in llm.requests[-1][-1]["content"]


def test_approve_plan_asks_operator_and_records_approval(ctx, box):
    plan_id = _proposed_plan(ctx)
    llm = ScriptedLLM([_call("approve_plan", plan_id=plan_id), Reply("Plan zatwierdzony.")])
    _, rec = _turn(llm, ctx, box=box)

    assert rec.finished[0][1] is None
    assert rec.asked[0].text.startswith(f"Plan {plan_id} (proposed)")
    assert _plan_statuses(ctx) == ["proposed", "approved"]
    assert ctx.store.all(subject="plan_paliwowy")[-1].value["operator"] == "wojt"
    log = [(e["kind"], e["name"]) for e in box.recent()]
    title = rec.asked[0].title
    assert log == [("prompt", "user"), ("permission_request", title), ("permission_decision", title),
                   ("tool_call", "approve_plan"), ("response", "agent")]
    decision = box.recent()[2]["payload"]
    assert decision == {"decision": ALLOW, "operator": "wojt"}
    approved = ctx.store.all(subject="plan_paliwowy")[-1].id
    assert box.recent()[3]["payload"]["event_ids"] == [approved]
    (copy,) = [b for b in list_backups("gmina", backup_dir(ctx.store)) if b.name.endswith("__approve_plan.db")]
    before = EventStore(copy, "gmina")
    assert [e.value["status"] for e in before.all(subject="plan_paliwowy")] == ["proposed"]
    before.close()


def test_rejected_plan_is_recorded_and_turn_goes_on(ctx):
    plan_id = _proposed_plan(ctx)
    llm = ScriptedLLM([_call("approve_plan", plan_id=plan_id), Reply("Plan odrzucony. Mogę policzyć nowy.")])
    result, rec = _turn(llm, ctx, decision=REJECT)

    assert rec.finished[0][1] is None
    assert _plan_statuses(ctx) == ["proposed", "rejected"]
    assert "odrzucony" in json.loads(llm.requests[1][-1]["content"])["wynik"]
    assert result.stop_reason == "end_turn"
    assert result.text.startswith("Plan odrzucony.")


def test_closed_dialog_changes_nothing(ctx):
    plan_id = _proposed_plan(ctx)
    _, rec = _turn(ScriptedLLM([_call("approve_plan", plan_id=plan_id), Reply("Bez decyzji.")]), ctx, decision=CANCELLED)

    assert rec.finished[0][1] == NO_DECISION
    assert _plan_statuses(ctx) == ["proposed"]


def test_plan_id_defaults_to_latest_plan(ctx):
    plan_id = _proposed_plan(ctx)
    _, rec = _turn(ScriptedLLM([_call("approve_plan"), Reply("Zatwierdzony.")]), ctx)
    assert rec.asked[0].details["plan_id"] == plan_id

    _turn(ScriptedLLM([_call("record_delivery", generator_id="AGR-P3", liters=90), Reply("Zapisano.")]), ctx)
    delivery = ctx.store.all(type="delivery")[-1]
    assert delivery.value["plan_id"] == plan_id


def test_no_plan_to_approve_says_what_to_do(ctx):
    _, rec = _turn(ScriptedLLM([_call("approve_plan"), Reply("Brak planu.")]), ctx)

    assert "propose_fuel_plan" in rec.finished[0][1]


def test_empty_plan_cannot_be_approved(empty_gmina):
    _turn(ScriptedLLM([_call("propose_fuel_plan"), Reply("Pusty plan.")]), empty_gmina)
    plan_id = empty_gmina.store.all(subject="plan_paliwowy")[-1].value["id"]
    _, rec = _turn(ScriptedLLM([_call("approve_plan", plan_id=plan_id), Reply("Nie da się.")]), empty_gmina)

    assert "pusty" in rec.finished[0][1]
    assert rec.asked == []
    assert _plan_statuses(empty_gmina) == ["proposed"]


def test_unknown_plan_is_an_error_without_dialog(ctx):
    _, rec = _turn(ScriptedLLM([_call("approve_plan", plan_id="plan-x"), Reply("Nie ma planu.")]), ctx)

    assert "plan-x" in rec.finished[0][1]
    assert rec.asked == []


def test_export_shows_fields_and_writes_after_consent(station):
    llm = ScriptedLLM([_call("export_bundle"), Reply("Pakiet zapisany.")])
    _, rec = _turn(llm, station)

    assert rec.started == ["ingest_source", "export_bundle"]
    assert [e for _, e in rec.finished] == [None, None]
    assert rec.asked[0].details["to_node"] == "gmina"
    text = rec.asked[0].text
    assert "paliwo_on_litry" in text and "dystrybutor_dziala" in text
    kept = text.split("Zostają w placówce")[1]
    assert "cena_on" in kept and "obroty_dzien" in kept
    assert "cena_on" not in rec.asked[0].details["fields"]
    assert len(list((station.root / "var/outbox").glob("*.golab"))) == 1


def test_export_refused_writes_nothing(station):
    llm = ScriptedLLM([_call("export_bundle"), Reply("Nie wysłano.")])
    _turn(llm, station, decision=REJECT)

    assert "Brak zgody" in json.loads(llm.requests[1][-1]["content"])["wynik"]
    assert not (station.root / "var/outbox").exists()


@pytest.mark.parametrize(
    "call, fragment",
    [
        (_call("no_such_tool"), "Nie ma narzędzia"),
        (_call("propose_fuel_plan", hours=-1), "Złe argumenty"),
        (_call("ingest_source", path="../../etc/passwd"), "poza katalog"),
        (_call("record_delivery", plan_id="plan-x", generator_id="AGR-P3", liters=10), "plan-x"),
    ],
)
def test_tool_errors_are_reported_to_llm(ctx, call, fragment):
    llm = ScriptedLLM([call, Reply("Nie udało się.")])
    _, rec = _turn(llm, ctx)

    assert fragment in rec.finished[0][1]
    assert fragment in json.loads(llm.requests[1][-1]["content"])["blad"]


def test_cancel_stops_before_next_llm_call(ctx):
    cancelled = threading.Event()
    cancelled.set()
    result, rec = _turn(ScriptedLLM([_call("fuel_ledger")]), ctx, cancelled=cancelled)

    assert result.stop_reason == "cancelled"
    assert rec.started == []


def test_data_without_tool_call_gets_one_nudge(ctx):
    llm = ScriptedLLM([Reply("AGR-P1: 24 h [ev:7f3a9c2d]."), _call("forecast_generators"), Reply("AGR-P3: 3.75 h.")])
    result, rec = _turn(llm, ctx)

    assert llm.requests[1][-1]["content"] == NO_TOOL
    assert rec.started == ["forecast_generators"]
    assert result.reply == "AGR-P3: 3.75 h."


def test_excel_loaded_by_code_does_not_skip_nudge(station):
    llm = ScriptedLLM([Reply("Uruchom preview_export [ev:placeholder]."), _call("preview_export"), Reply("1 zdarzenie.")])
    _, rec = _turn(llm, station)

    assert llm.requests[1][-1]["content"] == NO_TOOL
    assert rec.started == ["ingest_source", "preview_export"]


def test_operator_numbers_do_not_trigger_nudge(ctx):
    llm = ScriptedLLM([Reply("Przyjąłem: 120 l dla AGR-P3.")])
    _turn(llm, ctx, text="zatankowali 120 l do AGR-P3")

    assert len(llm.requests) == 1


def test_numbers_typed_by_operator_are_not_flagged(ctx):
    result, _ = _turn(ScriptedLLM([Reply("Przyjąłem: 120 l dla AGR-P3.")]), ctx, text="zatankowali 120 l do AGR-P3")

    assert "niezweryfikowane" not in result.text


@pytest.fixture
def gmina_node(tmp_path):
    root = tmp_path / "gmina"
    (root / "var/inbox").mkdir(parents=True)
    store = EventStore(tmp_path / "gmina.db", "gmina")
    yield ToolContext(store=store, node="gmina", root=root, operator="wojt")
    store.close()


def _keys(ctx, *, trusts=()):
    keys = generate_keys(ctx.node, ctx.root / KEYS_DIR)
    for other in trusts:
        trust(ctx.node, keys.public, other.root / KEYS_DIR / "trusted.json")
    return keys


def _ingest_station(station):
    tool = tools_for(station.node)["ingest_source"]
    tool.run(station, tool.input())


def _acp_export(station):
    _ingest_station(station)
    approval = tools_for(station.node)["export_bundle"].run(station, NoInput())
    approval.on_allow()
    (path,) = (station.root / "var/outbox").glob("*.golab")
    return approval, path


@pytest.mark.parametrize("with_keys", [True, False])
def test_acp_export_is_read_by_cli_import(station, gmina_node, tmp_path, capsys, with_keys):
    if with_keys:
        _keys(station, trusts=[gmina_node])
        _keys(gmina_node, trusts=[station])
    approval, path = _acp_export(station)

    assert approval.details["signed"] is approval.details["encrypted"] is with_keys
    assert ("Podpisany kluczem stacja-orlik i zaszyfrowany dla gmina" in approval.text) is with_keys
    assert ("NIEPODPISANY" in approval.text) is not with_keys
    assert path.read_bytes().startswith(MAGIC) is with_keys
    argv = ["import", "--db", str(tmp_path / "cli.db"), "--node", "gmina", str(path), "--keys-dir", str(gmina_node.root / KEYS_DIR)]
    assert main(argv) == 0
    assert "duplikaty 0" in capsys.readouterr().out


@pytest.mark.parametrize("with_keys", [True, False])
def test_cli_export_is_read_by_acp_import(station, gmina_node, tmp_path, with_keys):
    if with_keys:
        _keys(station, trusts=[gmina_node])
        _keys(gmina_node, trusts=[station])
    _ingest_station(station)
    argv = [
        "export", "--db", str(tmp_path / "stacja.db"), "--profile", str(station.root / "config/profiles/stacja_paliw.yaml"),
        "--to", "gmina", "--out", str(gmina_node.root / "var/inbox"), "--keys-dir", str(station.root / KEYS_DIR), "--yes",
    ]
    assert main(argv) == 0

    result = tools_for("gmina")["import_bundle"].run(gmina_node, BundleInput()).on_allow()
    assert result.data["signed"] is with_keys
    assert ("podpis sprawdzony" in result.summary) is with_keys
    assert result.data["added"] > 0 and gmina_node.store.all(node="stacja-orlik")


def test_export_with_keys_needs_trusted_recipient(station):
    _keys(station)
    llm = ScriptedLLM([_call("export_bundle"), Reply("Nie wysłano.")])
    _, rec = _turn(llm, station)

    assert rec.asked == []
    assert "golab trust --node gmina" in rec.finished[1][1]
    assert not (station.root / "var/outbox").exists()


def _unsigned(station, gmina):
    _keys(gmina)


def _unknown_sender(station, gmina):
    _keys(gmina, trusts=[station])
    _keys(station)


def _gmina_without_keys(station, gmina):
    trust("gmina", generate_keys("gmina", station.root / "elsewhere").public, station.root / KEYS_DIR / "trusted.json")
    _keys(station)


@pytest.mark.parametrize(
    "setup, fragment",
    [
        (_unsigned, "nie jest podpisany"),
        (_unknown_sender, "nieznanego węzła 'stacja-orlik'"),
        (_gmina_without_keys, "jest zaszyfrowany, a węzeł nie ma kluczy"),
    ],
)
def test_rejected_bundle_explains_and_imports_nothing(station, gmina_node, setup, fragment):
    setup(station, gmina_node)
    _, path = _acp_export(station)
    shutil.copy(path, gmina_node.root / "var/inbox")

    with pytest.raises(ToolError, match=fragment) as err:
        tools_for("gmina")["import_bundle"].run(gmina_node, BundleInput())
    assert "nic nie zostało zaimportowane" in str(err.value)
    assert gmina_node.store.all(node="stacja-orlik") == []


def test_history_keeps_tool_trace_without_stale_results(ctx):
    result, _ = _turn(ScriptedLLM([_call("forecast_generators"), Reply("AGR-P3: 3.75 h.")]), ctx, text="Co pierwsze?")

    assert [m["role"] for m in result.history] == ["user", "assistant", "tool", "assistant"]
    assert result.history[1]["tool_calls"][0]["function"]["name"] == "forecast_generators"
    assert result.history[2]["content"] == OLD_RESULT
    assert result.history[-1]["content"] == "AGR-P3: 3.75 h."


def test_history_keeps_only_first_sentence_without_citations(ctx):
    reply = "**Wniosek:** AGR-P3 pierwszy [ev:276c154d].\n\n- AGR-P3: 3.75 h [ev:276c154d]"
    result, _ = _turn(ScriptedLLM([_call("forecast_generators"), Reply(reply)]), ctx, text="Co pierwsze?")

    assert result.history[-1]["content"] == "**Wniosek:** AGR-P3 pierwszy."
    assert "3.75 h" in result.text


def test_history_without_tools_keeps_whole_reply(ctx):
    result, _ = _turn(ScriptedLLM([Reply("Dzień dobry.\nW czym pomóc?")]), ctx, text="Cześć")

    assert result.history[-1]["content"] == "Dzień dobry.\nW czym pomóc?"


def test_answer_from_history_without_tool_is_nudged(ctx, box):
    ctx.box = box
    history = [{"role": "user", "content": "?"}, {"role": "assistant", "content": "AGR-P3 pierwszy."}]
    llm = ScriptedLLM([Reply("Nic się nie działo."), _call("audit_log"), Reply("Pytano o prognozę.")])
    rec = Recorder()
    run_turn(llm, tools_for("gmina"), ctx, box, "s1", history, "Co się działo?", rec)

    assert llm.requests[1][-1]["content"] == NO_TOOL
    assert rec.started == ["audit_log"]


def test_answer_after_failed_tool_without_sources_is_unverified(ctx):
    # #224: explain_event zwrócił błąd, a model i tak stwierdził fakt bez [ev:…].
    llm = ScriptedLLM([_call("explain_event", ref="deadbeef"), Reply("Lodówka w aptece nie działa."), Reply("Lodówka nie działa.")])
    result, rec = _turn(llm, ctx, text="Skąd wiadomo, że lodówka w aptece nie działa?")

    assert any(error and "Nie ma wpisu" in error for _, error in rec.finished)
    assert not result.verified
    assert "brak źródła" in result.text
