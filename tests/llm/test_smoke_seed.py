import os
from pathlib import Path

from golab.llm.smoke import _seed, allow_unsigned
from golab.sync.bundle import ALLOW_UNSIGNED_ENV

REPO = Path(__file__).resolve().parents[2]


def test_seed_imports_its_unsigned_bundle_without_env(tmp_path, monkeypatch):
    monkeypatch.delenv(ALLOW_UNSIGNED_ENV)

    store = _seed(tmp_path, REPO, "gmina")
    try:
        assert store.all(node="stacja-orlik")
    finally:
        store.close()
    assert ALLOW_UNSIGNED_ENV not in os.environ


def test_allow_unsigned_restores_previous_value(monkeypatch):
    monkeypatch.setenv(ALLOW_UNSIGNED_ENV, "0")
    with allow_unsigned():
        assert os.environ[ALLOW_UNSIGNED_ENV] == "1"
    assert os.environ[ALLOW_UNSIGNED_ENV] == "0"
