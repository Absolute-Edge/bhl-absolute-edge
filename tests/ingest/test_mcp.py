"""#249: agent placówki woła przez MCP (stdio, JSON-RPC 2.0) narzędzie z systemu klienta: przykładowy magazyn apteki."""

from __future__ import annotations

import sys

import pytest

from golab.events.store import EventStore
from golab.ingest.mcp_client import McpClient, McpError, mcp_tool_result

NODE = "apteka-lipowa"


@pytest.fixture
def server(tmp_path):
    cmd = [sys.executable, "-m", "golab.ingest.system_apteki_mcp", str(tmp_path / "system_apteki.db")]
    with McpClient(cmd) as client:
        yield client


def test_handshake_names_the_server(server):
    assert server.server_name == "system-apteki"


def test_lists_stock_tool_with_input_schema(server):
    [tool] = server.list_tools()
    assert tool["name"] == "stan_magazynu"
    assert "nazwa" in tool["inputSchema"]["properties"]


def test_call_returns_stock_of_one_drug(server):
    out = server.call_tool("stan_magazynu", {"nazwa": "insulina"})
    assert out["structuredContent"]["leki"] == [{"nazwa": "insulina", "ilosc": 140, "jm": "op.", "wymaga_chlodu": True,
                                                  "cena_zl": 52.5}]
    assert "insulina: 140 op." in out["content"][0]["text"]


def test_call_without_name_returns_whole_stock(server):
    leki = server.call_tool("stan_magazynu", {})["structuredContent"]["leki"]
    assert len(leki) >= 3


def test_unknown_tool_is_an_error(server):
    with pytest.raises(McpError, match="nie_ma"):
        server.call_tool("nie_ma", {})


def test_read_is_logged_in_journal_with_source_and_stays_local(server, tmp_path):
    store = EventStore(tmp_path / "apteka.db", NODE)
    out = server.call_tool("stan_magazynu", {"nazwa": "insulina"})
    result = mcp_tool_result(store, "system-apteki", "stan_magazynu", {"nazwa": "insulina"}, out, "kierowniczka")
    [ev] = store.all(subject="odczyt_systemu")
    assert result.event_ids == [ev.id]
    assert ev.source.file == "mcp:system-apteki"
    assert ev.source.locator == 'stan_magazynu {"nazwa": "insulina"}'
    assert f"[ev:{ev.id[:8]}]" in result.summary and "140" in result.summary
    store.close()


def _cmd(tmp_path):
    return [sys.executable, "-m", "golab.ingest.system_apteki_mcp", str(tmp_path / "system_apteki.db")]


def test_discover_gives_specs_with_typed_input_model(tmp_path):
    from golab.ingest.mcp_client import discover, input_model

    [spec] = discover(_cmd(tmp_path))
    model = input_model(spec)
    assert model(nazwa="insulina").model_dump(exclude_none=True) == {"nazwa": "insulina"}
    assert model().model_dump(exclude_none=True) == {}
    assert model.model_json_schema()["properties"]["nazwa"]["description"] == "np. insulina"


def test_call_once_starts_server_and_logs_read(tmp_path):
    from golab.ingest.mcp_client import call_once

    store = EventStore(tmp_path / "apteka.db", NODE)
    result = call_once(_cmd(tmp_path), "stan_magazynu", {"nazwa": "szczepionki"}, store, "kierowniczka")
    assert "szczepionki: 35 szt." in result.summary
    assert store.get(result.event_ids[0]).source.file == "mcp:system-apteki"
    store.close()


def test_mcp_read_never_leaves_the_pharmacy(tmp_path):
    # Do gminy idą tylko tematy z białej listy profilu; odczyt z systemu klienta (z ceną) zostaje lokalnie.
    from golab.ingest.mcp_client import call_once
    from golab.profiles import load_profiles
    from golab.sync.bundle import preview_export

    store = EventStore(tmp_path / "apteka.db", NODE)
    call_once(_cmd(tmp_path), "stan_magazynu", {"nazwa": "insulina"}, store, "kierowniczka")
    bundle = preview_export(store, load_profiles()[NODE], "gmina")
    assert "cena_zl" not in str(bundle) and "odczyt_systemu" not in str(bundle)
    store.close()


def test_golab_mcp_adds_client_tools_to_facility_only(tmp_path, monkeypatch):
    import shlex

    from golab.acp.tools import MCP_ENV, NoInput, ToolContext, tools_for  # noqa: F401

    monkeypatch.setenv(MCP_ENV, shlex.join(_cmd(tmp_path)))
    tool = tools_for(NODE)["mcp_stan_magazynu"]
    assert "MCP" in tool.description and tool.schema()["function"]["parameters"]["properties"]["nazwa"]
    assert "mcp_stan_magazynu" not in tools_for("gmina")

    store = EventStore(tmp_path / "apteka.db", NODE)
    ctx = ToolContext(store=store, node=NODE, root=tmp_path, operator="kierowniczka")
    result = tool.run(ctx, tool.input(nazwa="insulina"))
    assert "insulina: 140 op." in result.summary and result.event_ids
    store.close()


def test_without_golab_mcp_facility_tools_are_unchanged(monkeypatch):
    from golab.acp.tools import MCP_ENV, tools_for

    monkeypatch.delenv(MCP_ENV, raising=False)
    assert not [n for n in tools_for(NODE) if n.startswith("mcp_")]
