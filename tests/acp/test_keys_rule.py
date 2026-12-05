"""#78: ACP stosuje tę samą regułę kluczy co golab export/import (fail-closed)."""

import shutil
from pathlib import Path

import pytest

from golab.acp.tools import BundleInput, NoInput, ToolContext, ToolError, tools_for
from golab.events.store import EventStore
from golab.profiles import load_profile
from golab.sync.bundle import ALLOW_UNSIGNED_ENV, preview_export, write_bundle
from golab.sync.crypto import KEYS_DIR, generate_keys, trust

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def station(tmp_path):
    root = tmp_path / "stacja"
    for name in ("config/profiles", "data/stacja_orlik"):
        shutil.copytree(REPO / name, root / name)
    store = EventStore(tmp_path / "stacja.db", "stacja-orlik")
    ctx = ToolContext(store=store, node="stacja-orlik", root=root, operator="wlasciciel")
    tool = tools_for(ctx.node)["ingest_source"]
    tool.run(ctx, tool.input())
    yield ctx
    store.close()


@pytest.fixture
def gmina(tmp_path, station):
    root = tmp_path / "gmina"
    (root / "var/inbox").mkdir(parents=True)
    write_bundle(preview_export(station.store, load_profile(station.root / "config/profiles/stacja_paliw.yaml"), "gmina"), root / "var/inbox")
    store = EventStore(tmp_path / "gmina.db", "gmina")
    yield ToolContext(store=store, node="gmina", root=root, operator="wojt")
    store.close()


def _export(ctx):
    return tools_for(ctx.node)["export_bundle"].run(ctx, NoInput())


def _import(ctx):
    return tools_for(ctx.node)["import_bundle"].run(ctx, BundleInput())


def _lost_key(ctx):
    trust("inny", generate_keys("inny", ctx.root / "elsewhere").public, ctx.root / KEYS_DIR / "trusted.json")


def test_export_without_keys_is_refused_by_default(station, monkeypatch):
    monkeypatch.delenv(ALLOW_UNSIGNED_ENV)

    with pytest.raises(ToolError, match="pakiety bez podpisu są wyłączone") as err:
        _export(station)
    assert f"golab keys --node {station.node}" in str(err.value)
    assert ALLOW_UNSIGNED_ENV in str(err.value)
    assert not (station.root / "var/outbox").exists()


def test_import_without_keys_is_refused_by_default(gmina, monkeypatch):
    monkeypatch.delenv(ALLOW_UNSIGNED_ENV)

    with pytest.raises(ToolError, match="pakiety bez podpisu są wyłączone"):
        _import(gmina)
    assert gmina.store.all(node="stacja-orlik") == []


def test_unsigned_mode_marks_export_as_unsigned(station):
    approval = _export(station)

    assert approval.details["signed"] is False
    assert "NIEPODPISANY" in approval.text


@pytest.mark.parametrize("unsigned", [True, False])
def test_trusted_without_own_key_is_an_error_even_in_unsigned_mode(station, gmina, monkeypatch, unsigned):
    if not unsigned:
        monkeypatch.delenv(ALLOW_UNSIGNED_ENV)
    _lost_key(station)
    _lost_key(gmina)

    with pytest.raises(ToolError, match=r"brak klucza węzła var/keys/stacja-orlik\.key"):
        _export(station)
    with pytest.raises(ToolError, match=r"brak klucza węzła var/keys/gmina\.key"):
        _import(gmina)
    assert not (station.root / "var/outbox").exists()
    assert gmina.store.all(node="stacja-orlik") == []

