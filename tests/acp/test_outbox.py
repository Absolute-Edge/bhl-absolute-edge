"""Pakiet z Air prosto na pendrive: export_bundle zapisuje do GOLAB_OUTBOX (#139, test na 2 laptopy)."""

import shutil
from pathlib import Path

import pytest

from golab.acp.bundles import OUTBOX_ENV
from golab.acp.tools import NoInput, SourceInput, ToolContext, ToolError, tools_for
from golab.events.store import EventStore
from golab.sync.bundle import ALLOW_UNSIGNED_ENV
from golab.sync.crypto import generate_keys, trust

REPO = Path(__file__).resolve().parents[2]
NODE = "apteka-lipowa"
CARD = f"data/gmina_v2/placowki/{NODE}.xlsx"


@pytest.fixture
def apteka(tmp_path, monkeypatch):
    monkeypatch.delenv(ALLOW_UNSIGNED_ENV, raising=False)
    monkeypatch.delenv(OUTBOX_ENV, raising=False)
    root = tmp_path / "apteka"
    shutil.copytree(REPO / "config/profiles", root / "config/profiles")
    (root / CARD).parent.mkdir(parents=True)
    shutil.copy(REPO / CARD, root / CARD)
    store = EventStore(tmp_path / "apteka.db", NODE)
    ctx = ToolContext(store=store, node=NODE, root=root, operator="kierowniczka", keys_dir=Path("var/laptop_a/keys"))
    keys = root / ctx.keys_dir
    generate_keys(NODE, keys)
    gmina = generate_keys("gmina", tmp_path / "gmina_keys")
    trust("gmina", gmina.public, keys / "trusted.json")
    tools_for(NODE)["ingest_source"].run(ctx, SourceInput())
    yield ctx
    store.close()


def _export(ctx):
    return tools_for(NODE)["export_bundle"].run(ctx, NoInput())


def test_default_outbox_stays_in_project(apteka):
    approval = _export(apteka)
    assert "var/outbox" in approval.text
    approval.on_allow()
    assert len(list((apteka.root / "var/outbox").glob(f"{NODE}__gmina__*.golab"))) == 1


def test_outbox_env_writes_bundle_to_pendrive(apteka, tmp_path, monkeypatch):
    pendrive = tmp_path / "pendrive" / "golab"
    pendrive.mkdir(parents=True)
    monkeypatch.setenv(OUTBOX_ENV, str(pendrive))
    approval = _export(apteka)
    assert str(pendrive) in approval.text
    result = approval.on_allow()
    [path] = pendrive.glob(f"{NODE}__gmina__*.golab")
    assert str(path) in result.summary
    assert not (apteka.root / "var/outbox").exists()


def test_outbox_relative_to_project_root(apteka, monkeypatch):
    (apteka.root / "var/pendrive").mkdir(parents=True)
    monkeypatch.setenv(OUTBOX_ENV, "var/pendrive")
    _export(apteka).on_allow()
    assert len(list((apteka.root / "var/pendrive").glob("*.golab"))) == 1


def test_missing_pendrive_is_an_error_before_consent(apteka, tmp_path, monkeypatch):
    missing = tmp_path / "niewpiety" / "golab"
    monkeypatch.setenv(OUTBOX_ENV, str(missing))
    with pytest.raises(ToolError, match="niewpiety"):
        _export(apteka)
    assert not missing.exists()
